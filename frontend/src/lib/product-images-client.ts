export type SellerImage = {
  product_image_id: string;
  url: string | null;
  is_primary: boolean;
  sort_order: number;
};
const record = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const id = (v: unknown): v is string =>
  typeof v === "string" &&
  /^[1-9]\d{0,18}$/.test(v) &&
  BigInt(v) <= BigInt("9223372036854775807");
export function httpsUrl(v: unknown): v is string {
  if (typeof v !== "string") return false;
  try {
    const u = new URL(v);
    return u.protocol === "https:" && !u.username && !u.password;
  } catch {
    return false;
  }
}
export type ImagePhase = "grant" | "s3" | "finalize" | "update" | "delete";
const phaseLabels: Record<ImagePhase, string> = {
  grant: "Xin quyền tải ảnh", s3: "Gửi file lên S3", finalize: "Xác nhận và liên kết ảnh",
  update: "Cập nhật ảnh", delete: "Bỏ liên kết ảnh",
};
export class ImageFailure extends Error {
  constructor(public code: string, public phase?: ImagePhase,
    public httpStatus?: number, public requestId?: string) {
    super(
      (
        {
          STORAGE_NOT_CONFIGURED: "Chưa cấu hình kho ảnh S3.",
          INVALID_IMAGE:
            "Ảnh không hợp lệ hoặc đã hết hạn. Chọn JPEG, PNG hoặc WebP tối đa 5 MiB và 4096 px mỗi chiều.",
          IMAGE_EXISTS:
            "Ảnh đã được liên kết. Tải lại danh sách ảnh để kiểm tra.",
          IMAGE_CONFLICT: "Ảnh đã thay đổi. Hãy tải một ảnh mới.",
          NOT_FOUND: "Không tìm thấy sản phẩm hoặc ảnh.",
          VALIDATION_ERROR: "Thông tin ảnh chưa hợp lệ.",
          AUTH_REQUIRED: "Phiên đăng nhập đã hết hạn.",
          TOKEN_EXPIRED: "Phiên đăng nhập đã hết hạn.",
          INVALID_TOKEN: "Phiên đăng nhập đã hết hạn.",
          USER_LOCKED: "Tài khoản đã bị khóa.",
          SHOP_NOT_APPROVED: "Gian hàng không được phép quản lý ảnh.",
          FORBIDDEN: "Bạn không có quyền quản lý ảnh.",
          CSRF_FAILED: "Phiên xác thực đã thay đổi. Hãy tải lại trang.",
          S3_UPLOAD_FORBIDDEN: "S3 từ chối upload. Cần kiểm tra quyền upload và hạn của yêu cầu.",
          S3_UPLOAD_REJECTED: "S3 không chấp nhận file tải lên. Cần kiểm tra chính sách upload.",
          S3_UPLOAD_NETWORK: "Không gửi được file lên S3. Kiểm tra kết nối và CORS cho tên miền đang dùng.",
        } as Record<string, string>
      )[code] ??
        "Chưa xác minh được kết quả. Tải lại danh sách ảnh trước khi thao tác tiếp.",
    );
    if (phase) this.message = `${phaseLabels[phase]}: ${this.message}`;
    if (httpStatus) this.message += ` HTTP ${httpStatus}.`;
    if (requestId) this.message += ` Mã đối chiếu: ${requestId}.`;
  }
}
async function imageStep<T>(phase: ImagePhase, operation: () => Promise<T>): Promise<T> {
  try { return await operation(); }
  catch (failure) {
    if (failure instanceof ImageFailure)
      throw new ImageFailure(failure.code, phase, failure.httpStatus, failure.requestId);
    throw new ImageFailure("UNAVAILABLE", phase);
  }
}
async function request(
  path: string,
  signal: AbortSignal,
  init?: RequestInit,
): Promise<unknown> {
  try {
    const response = await fetch(path, {
      ...init,
      credentials: "same-origin",
      cache: "no-store",
      signal: AbortSignal.any([signal, AbortSignal.timeout(20000)]),
    });
    if (response.status === 204) return null;
    const value: unknown = await response.json().catch(() => null);
    if (!response.ok) {
      const rawId = record(value) && record(value.error)
        ? value.error.request_id : response.headers.get("X-Request-ID");
      const requestId = typeof rawId === "string" &&
        /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(rawId) ? rawId : undefined;
      throw new ImageFailure(
        record(value) &&
        record(value.error) &&
        typeof value.error.code === "string"
          ? value.error.code
          : "UNAVAILABLE", undefined, response.status, requestId,
      );
    }
    return value;
  } catch (e) {
    if (e instanceof ImageFailure) throw e;
    throw new ImageFailure("UNAVAILABLE");
  }
}
export function imagesFrom(value: unknown): SellerImage[] | null {
  if (!Array.isArray(value)) return null;
  const items: SellerImage[] = [];
  for (const v of value) {
    if (
      !record(v) ||
      !id(v.product_image_id) ||
      !(v.url === null || httpsUrl(v.url)) ||
      typeof v.is_primary !== "boolean" ||
      !Number.isInteger(v.sort_order) ||
      Number(v.sort_order) < 0 ||
      Number(v.sort_order) > 2147483647
    )
      return null;
    items.push({
      product_image_id: v.product_image_id,
      url: v.url,
      is_primary: v.is_primary,
      sort_order: Number(v.sort_order),
    });
  }
  return new Set(items.map((v) => v.product_image_id)).size === items.length &&
    items.filter((v) => v.is_primary).length <= 1
    ? items
    : null;
}
export async function readImages(
  productId: string,
  shopId: string,
  signal: AbortSignal,
) {
  if (!id(productId) || !id(shopId)) throw new ImageFailure("NOT_FOUND");
  const value = await request(`/api/v1/seller/products/${productId}`, signal);
  if (
    !record(value) ||
    !record(value.data) ||
    value.data.product_id !== productId ||
    !record(value.data.shop) ||
    value.data.shop.shop_id !== shopId
  )
    throw new ImageFailure("UNAVAILABLE");
  const images = imagesFrom(value.data.images);
  if (!images) throw new ImageFailure("UNAVAILABLE");
  return images;
}
async function mutate(
  productId: string,
  signal: AbortSignal,
  resource: string,
  method: "POST" | "PATCH" | "DELETE",
  data?: Record<string, unknown>,
) {
  if (!id(productId)) throw new ImageFailure("NOT_FOUND");
  const csrf = await request("/api/v1/auth/csrf", signal);
  if (
    !record(csrf) ||
    !record(csrf.data) ||
    typeof csrf.data.csrf_token !== "string"
  )
    throw new ImageFailure("UNAVAILABLE");
  return request(
    `/api/v1/seller/products/${productId}/images${resource ? `/${resource}` : ""}`,
    signal,
    {
      method,
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrf.data.csrf_token,
      },
      ...(data ? { body: JSON.stringify(data) } : {}),
    },
  );
}
export async function uploadImage(
  productId: string,
  file: File,
  primary: boolean,
  signal: AbortSignal,
  onProgress?: (phase: ImagePhase) => void,
) {
  if (
    !["image/jpeg", "image/png", "image/webp"].includes(file.type) ||
    file.size < 1 ||
    file.size > 5 * 1024 * 1024
  )
    throw new ImageFailure("INVALID_IMAGE");
  onProgress?.("grant");
  const grant = await imageStep("grant", () => mutate(productId, signal, "upload-url", "POST", {
    content_type: file.type,
    size_bytes: file.size,
  }));
  if (
    !record(grant) ||
    !httpsUrl(grant.upload_url) ||
    !record(grant.fields) ||
    typeof grant.image_key !== "string" ||
    grant.fields.key !== grant.image_key ||
    typeof grant.expires_at !== "string" ||
    !Number.isFinite(Date.parse(grant.expires_at)) ||
    Date.parse(grant.expires_at) <= Date.now()
  )
    throw new ImageFailure("UNAVAILABLE", "grant");
  const body = new FormData();
  for (const [key, value] of Object.entries(grant.fields)) {
    if (typeof value !== "string") throw new ImageFailure("UNAVAILABLE", "grant");
    body.append(key, value);
  }
  body.append("file", file);
  onProgress?.("s3");
  try {
    const response = await fetch(grant.upload_url, {
      method: "POST",
      body,
      credentials: "omit",
      referrerPolicy: "no-referrer",
      signal: AbortSignal.any([signal, AbortSignal.timeout(60000)]),
    });
    if (!response.ok) throw new ImageFailure(
      response.status === 403 ? "S3_UPLOAD_FORBIDDEN" : "S3_UPLOAD_REJECTED",
      "s3", response.status,
    );
  } catch (e) {
    if (e instanceof ImageFailure) throw e;
    throw new ImageFailure("S3_UPLOAD_NETWORK", "s3");
  }
  onProgress?.("finalize");
  const value = await imageStep("finalize", () => mutate(productId, signal, "", "POST", {
    image_key: grant.image_key,
    is_primary: primary,
    sort_order: 0,
  }));
  if (
    !record(value) ||
    !record(value.data) ||
    value.data.product_id !== productId ||
    !imagesFrom([value.data])
  )
    throw new ImageFailure("UNAVAILABLE", "finalize");
}
export async function updateImage(
  productId: string,
  imageId: string,
  signal: AbortSignal,
  patch: { is_primary?: boolean; sort_order?: number } | null,
) {
  if (!id(imageId)) throw new ImageFailure("NOT_FOUND");
  const data = patch
    ? {
        ...(patch.is_primary !== undefined
          ? { is_primary: patch.is_primary }
          : {}),
        ...(patch.sort_order !== undefined
          ? { sort_order: patch.sort_order }
          : {}),
      }
    : undefined;
  const value = await imageStep(patch ? "update" : "delete", () => mutate(
    productId,
    signal,
    imageId,
    patch ? "PATCH" : "DELETE",
    data,
  ));
  if (
    patch &&
    (!record(value) ||
      !record(value.data) ||
      value.data.product_id !== productId ||
      value.data.product_image_id !== imageId ||
      !imagesFrom([value.data]))
  )
    throw new ImageFailure("UNAVAILABLE", patch ? "update" : "delete");
}
