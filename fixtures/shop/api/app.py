"""Shop API: the route table is the single source of the contract (openapi.json is generated from it)."""
from dataclasses import dataclass

ITEMS = [{"id": 1, "name": "apple", "price": 0.5}, {"id": 2, "name": "pear", "price": 0.7}]

# method, path, operationId, summary, request body schema name or None, response schema name
ROUTES = [
    ("get", "/items", "list_items", "List items", None, "ItemList"),
    ("get", "/items/{id}", "get_item", "Get one item", None, "Item"),
    ("post", "/items", "create_item", "Create an item", "NewItem", "Item"),
]

SCHEMAS = {
    "Item": {"type": "object", "required": ["id", "name", "price"],
             "properties": {"id": {"type": "integer"}, "name": {"type": "string"}, "price": {"type": "number"}}},
    "NewItem": {"type": "object", "required": ["name", "price"],
                "properties": {"name": {"type": "string"}, "price": {"type": "number"}}},
    "ItemList": {"type": "array", "items": {"$ref": "#/components/schemas/Item"}},
}


@dataclass
class Response:
    status: int
    body: object


def handle(method, path, body=None):
    """Dispatch one request against the in-memory item list."""
    if method == "get" and path == "/items":
        return Response(200, list(ITEMS))
    if method == "get" and path.startswith("/items/"):
        found = [i for i in ITEMS if str(i["id"]) == path.rsplit("/", 1)[1]]
        return Response(200, found[0]) if found else Response(404, {"error": "not found"})
    if method == "post" and path == "/items":
        item = {"id": max(i["id"] for i in ITEMS) + 1, **body}
        ITEMS.append(item)
        return Response(201, item)
    return Response(404, {"error": "no route"})
