export interface Action {
  to?: string
  stock?: string
  changes?: Record<string, string>
  back?: boolean
}
export interface Row extends Action {
  cells: string[]
}
export type Block =
  | { text: string }
  | { metric: string[] }
  | { facts: string[][] }
  | { columns: string[]; rows: Row[] }
  | { actions: (Action & { label: string })[] }
export interface WorkspacePage {
  title: string
  panels: { heading: string; blocks: Block[] }[]
}
