from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError

from app.core.errors import APIError
from app.db.locks import lock_category_tree
from app.models import CartItem, Inventory, OrderItem, Product
from app.models.extensions import inventory_movements, product_price_history
from app.repositories.seller_products import SellerProductRepository
from app.schemas.seller_products import (
    ProductCreate,
    ProductPatch,
    SellerProduct,
    SellerProductList,
    SellerQuery,
)
from app.services.access import AccessPolicy
from app.services.history import AUDIT_FIELDS, audit, price_history, stock_history
from app.services.product_projection import management_products
from app.services.storage import ObjectStorage


class SellerProductService:
    def __init__(self, access: AccessPolicy, storage: ObjectStorage | None = None):
        self.storage = storage
        self.access = access
        self.session = access.repository.session
        # User was locked by WriteAccess. Category must precede shop/product.
        if access.repository.write:
            lock_category_tree(self.session)
        shop = access.selling_shop()
        self.repository = SellerProductRepository(self.session, int(shop.shop_id))

    def project(self, rows):
        return management_products(
            rows, self.repository.images([row["product_id"] for row in rows]), self.storage
        )

    def detail(self, product_id: int) -> SellerProduct:
        row = self.repository.detail(product_id)
        if row is None:
            raise APIError(404, "NOT_FOUND", "Không tìm thấy sản phẩm")
        return self.project([row])[0]

    def list(self, query: SellerQuery) -> SellerProductList:
        rows, total = self.repository.list(query)
        return SellerProductList(
            items=self.project(rows),
            total=total,
            page=query.page,
            page_size=query.page_size,
            image_upload_enabled=bool(self.storage and self.storage.settings.s3_bucket),
        )

    def category(self, category_id: int):
        if not self.repository.valid_category(category_id):
            raise APIError(422, "INVALID_CATEGORY", "Danh mục không hợp lệ hoặc đã bị ẩn")

    def flush(self):
        try:
            self.session.flush()
        except IntegrityError as exc:
            if (
                getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
                == "uq_products_shop_sku"
            ):
                raise APIError(409, "SKU_EXISTS", "SKU đã tồn tại trong gian hàng") from exc
            raise

    def create(self, payload: ProductCreate) -> SellerProduct:
        self.category(payload.category_id)
        product = Product(
            shop_id=self.repository.shop_id, **payload.model_dump(exclude={"initial_quantity"})
        )
        self.session.add(product)
        self.flush()
        self.session.add(
            Inventory(product_id=product.product_id, quantity=payload.initial_quantity)
        )
        self.flush()
        audit(
            self.session, self.access.principal.user_id, "products", product.product_id,
            "INSERT", after={k: getattr(product, k) for k in AUDIT_FIELDS["products"]},
        )
        stock_history(
            self.session, self.access.principal.user_id, product.product_id,
            0, payload.initial_quantity, "IMPORT",
        )
        return self.detail(product.product_id)

    def patch(self, product_id: int, payload: ProductPatch) -> SellerProduct:
        product = self.repository.owned(product_id, write=True)
        if product is None:
            raise APIError(404, "NOT_FOUND", "Không tìm thấy sản phẩm")
        if payload.category_id is not None:
            self.category(payload.category_id)
        before = {k: getattr(product, k) for k in AUDIT_FIELDS["products"]}
        for name, value in payload.model_dump(exclude_unset=True).items():
            setattr(product, name, value)
        product.updated_at = func.now()
        self.flush()
        price_history(
            self.session, self.access.principal.user_id, product_id, before["price"], product.price
        )
        audit(
            self.session, self.access.principal.user_id, "products", product_id, "UPDATE",
            before, {k: getattr(product, k) for k in AUDIT_FIELDS["products"]},
        )
        return self.detail(product_id)

    def hide(self, product_id: int) -> SellerProduct:
        product = self.repository.owned(product_id, write=True)
        if product is None:
            raise APIError(404, "NOT_FOUND", "Không tìm thấy sản phẩm")
        if product.is_active:
            product.is_active = False
            product.updated_at = func.now()
            self.flush()
            audit(
                self.session, self.access.principal.user_id, "products", product_id, "UPDATE",
                {"is_active": True}, {"is_active": False},
            )
        return self.detail(product_id)

    def delete(self, product_id: int) -> None:
        product = self.repository.owned(product_id, write=True)
        if product is None:
            raise APIError(404, "NOT_FOUND", "Không tìm thấy sản phẩm")
        before = {k: getattr(product, k) for k in AUDIT_FIELDS["products"]}
        self.session.scalar(
            select(Inventory).where(Inventory.product_id == product_id).with_for_update()
        )
        # The product lock serializes deletion with writers that reference it.
        # Only non-transactional stock/price history may be removed. Even a
        # cancelled order or a historical SALE/RETURN still protects the product.
        blocked = any(
            self.session.scalar(select(query.exists()))
            for query in (
                select(CartItem).where(CartItem.product_id == product_id),
                select(OrderItem).where(OrderItem.product_id == product_id),
                select(inventory_movements).where(
                    inventory_movements.c.product_id == product_id,
                    or_(
                        inventory_movements.c.order_id.is_not(None),
                        inventory_movements.c.movement_type.not_in(("IMPORT", "ADJUSTMENT")),
                    ),
                ),
            )
        )
        if blocked:
            raise APIError(
                409, "PRODUCT_IN_USE",
                "Sản phẩm có giỏ hàng hoặc lịch sử giao dịch; không thể xóa vĩnh viễn",
            )
        try:
            # All deletes and the DELETE audit share the caller's transaction.
            # Product images cascade in PostgreSQL; do not delete S3 objects
            # here, since those cannot be restored by a database rollback.
            self.session.execute(delete(product_price_history).where(
                product_price_history.c.product_id == product_id
            ))
            self.session.execute(delete(inventory_movements).where(
                inventory_movements.c.product_id == product_id
            ))
            self.session.execute(delete(Inventory).where(Inventory.product_id == product_id))
            self.session.delete(product)
            self.session.flush()
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == "23503":
                raise APIError(
                    409,
                    "PRODUCT_IN_USE",
                    "Sản phẩm có dữ liệu giao dịch liên quan; không thể xóa vĩnh viễn",
                ) from exc
            raise
        audit(
            self.session, self.access.principal.user_id, "products", product_id,
            "DELETE", before=before,
        )
