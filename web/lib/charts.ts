/** One number. If it was measured on a sample, it has a 95% range and the size of the sample. */
export type Value = { value: number; low?: number; high?: number; of?: number };

export type Chart = {
  id: string;
  title: string;
  says: string;
  /** Where Tillkeeper does badly. */
  weak: string;
  kind: "benchmark" | "simulated" | "test-chain";
  form: "bars" | "dots";
  unit: "share" | "usd" | "times";
  series: string[];
  rows: { name: string; values: (Value | null)[] }[];
  page: string;
};
