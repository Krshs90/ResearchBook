/** Backend đếm vị trí theo code point Python; JS cắt chuỗi theo UTF-16 nên emoji chiếm 2 đơn vị.
 * Trả về hàm đổi vị trí; nhớ chỗ vừa đổi nên đổi lần lượt các trang tăng dần chỉ duyệt văn bản một lần. */
export function utf16Offsets(text: string): (target: number) => number {
  if (!/[\ud800-\udbff]/.test(text)) return (target) => Math.max(0, Math.min(target, text.length));
  let point = 0;
  let index = 0;
  return (target) => {
    if (target < point) point = index = 0;
    while (index < text.length && point < target) {
      index += text.codePointAt(index)! > 0xffff ? 2 : 1;
      point += 1;
    }
    return index;
  };
}
