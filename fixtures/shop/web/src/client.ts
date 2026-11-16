import type { Item, NewItem } from "./api/schema";

// Not compiled in the fixture (no tsc); it only shows what consumes the generated types.
export async function listItems(base: string): Promise<Item[]> {
  return (await fetch(`${base}/items`)).json();
}

export async function createItem(base: string, body: NewItem): Promise<Item> {
  const res = await fetch(`${base}/items`, { method: "POST", body: JSON.stringify(body) });
  return res.json();
}
