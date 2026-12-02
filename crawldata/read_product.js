function ExecuteScript() {
  var text = document.body.innerText;
  var challengeText = [document.title || '', text.slice(0, 5000)].join('\n');
  if (/\/verify\/|\/captcha|security-check|challenge/.test(location.pathname + ' ' + location.href) ||
      /chưa thể hoàn tất xác thực|verify you are human|verification required|security verification|security check|robot|captcha|capcha|xác minh|xác thực|kéo thanh|drag the slider|thử lại|try again/i.test(challengeText)) {
    return JSON.stringify({url:location.href,status:'CHALLENGE'});
  }
  if (/sản phẩm không tồn tại|sản phẩm đã bị xoá|sản phẩm đã bị xóa|product not found|this product is no longer available|page not found/i.test(text)) {
    return JSON.stringify({url:location.href,status:'NO_PRODUCT'});
  }
  var h = document.querySelector('h1');
  if (!h) return JSON.stringify({url:location.href,status:'WAIT_PRODUCT'});
  var heading = /Product Description|MÔ TẢ SẢN PHẨM/i.exec(text);
  var desc = heading ? text.slice(heading.index + heading[0].length)
    .split(/Product Ratings|ĐÁNH GIÁ SẢN PHẨM|Related Products/i)[0].trim() : '';
  var tail = text.slice(text.lastIndexOf(h.innerText) + h.innerText.length);
  // Shopee varies between English and Vietnamese labels. Search several
  // nearby blocks, then fall back to the first currency value on the page.
  var priceBlock = text.match(/(?:Report|Báo cáo|Giá sản phẩm|Price)\s*\n([\s\S]{0,400})/i);
  var block = priceBlock ? priceBlock[1] : tail.slice(0,800);
  var price = block.match(/(?:₫\s*[0-9][0-9.,]*|[0-9][0-9.,]*\s*₫)/);
  if (!price) price = text.match(/(?:₫\s*[0-9][0-9.,]*|[0-9][0-9.,]*\s*₫)/);
  var priceType = 'DISPLAYED_PRICE';
  // Prefer the crossed-out/list price and explicit pre-voucher labels.
  var originalNodes = Array.from(document.querySelectorAll('del,s,[class*="origin" i],[class*="before" i]'));
  var original = originalNodes.map(function (el) {
    return (el.innerText || '').match(/(?:₫\s*[0-9][0-9.,]*|[0-9][0-9.,]*\s*₫)/);
  }).find(Boolean);
  var labelled = text.match(/(?:Giá gốc|Giá niêm yết|Original Price|Before Voucher|Trước khi áp mã)[^\n]{0,100}?((?:₫\s*[0-9][0-9.,]*|[0-9][0-9.,]*\s*₫))/i);
  if (original) {
    price = original;
    priceType = 'BASE_PRICE';
  } else if (labelled) {
    price = [labelled[1]];
    priceType = 'BASE_PRICE';
  }
  if (!price) {
    var anchors = Array.from(document.querySelectorAll('h2,h3,div,span'));
    var anchor = anchors.find(function (el) {
      return /Product Description|MÔ TẢ SẢN PHẨM/i.test((el.innerText || '').trim());
    });
    if (anchor) anchor.scrollIntoView({block:'center'});
    window.scrollBy(0, 1200);
    window.scrollTo(0, document.body.scrollHeight);
    return JSON.stringify({url:location.href,status:'WAIT_PRICE'});
  }
  if (desc.length < 50) {
    // Keep trying to lazy-load the description, but do not block the queue
    // forever when the product exposes no usable description.
    window.__descriptionAttempts = (window.__descriptionAttempts || 0) + 1;
    if (window.__descriptionAttempts < 4) {
      var anchors = Array.from(document.querySelectorAll('h2,h3,div,span'));
      var anchor = anchors.find(function (el) {
        return /Product Description|MÔ TẢ SẢN PHẨM/i.test((el.innerText || '').trim());
      });
      if (anchor) anchor.scrollIntoView({block:'center'});
      window.scrollBy(0, 1200);
      window.scrollTo(0, document.body.scrollHeight);
      return JSON.stringify({url:location.href,status:'WAIT_DESCRIPTION'});
    }
    desc = 'KHÔNG CÓ MÔ TẢ';
  }
  return JSON.stringify({
    name:h.innerText, url:location.href,
    price:price ? price[0] : '',
    price_type:priceType,
    description:desc,
    checked_at:new Date().toISOString(),
    origin:'POWER_AUTOMATE',
    status:'SUCCESS'
  });
}
