/** Shift an ordinary decimal string without binary floating-point arithmetic. */
export function shiftDecimal(value: string, places: number): string {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value.trim());
  if (!match) throw new Error("Enter an ordinary decimal number without separators.");
  const digits = match[2] + (match[3] ?? "");
  const point = match[2].length + places;
  const moved = point <= 0 ? `0.${"0".repeat(-point)}${digits}`
    : point >= digits.length ? digits + "0".repeat(point - digits.length)
    : `${digits.slice(0, point)}.${digits.slice(point)}`;
  const [whole, fraction = ""] = moved.split(".");
  const normalized = `${whole.replace(/^0+(?=\d)/, "")}${fraction.replace(/0+$/, "") ? `.${fraction.replace(/0+$/, "")}` : ""}`;
  return `${/^0(?:\.0*)?$/.test(normalized) ? "" : match[1]}${normalized}`;
}
