// Every input that takes a number shows it with a comma at each thousand while it is typed.
// The form keeps the number without commas, so what is sent and what is checked do not change.

// "1234567.5" becomes "1,234,567.5". What is still being typed stays as typed: a lone minus, a dot at the end, the digits after the dot.
export function grouped(raw: string | number | null | undefined): string {
  const text = String(raw ?? '')
  const [whole, ...rest] = text.split('.')
  const sign = whole.trimStart().startsWith('-') ? '-' : ''
  const digits = whole.replace(/[^\d]/g, '')
  // Letters are left alone, so a wrong entry is still seen and refused by the form's own check.
  if (/[^\d,\s-]/.test(whole)) return text
  return sign + digits.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (rest.length ? '.' + rest.join('') : '')
}

// What the input holds, back to the number the form keeps.
export const ungrouped = (text: string) => text.replace(/,/g, '')
