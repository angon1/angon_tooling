"""OpenAPI change classification (ADR 0013 section 5): angon.contracts.openapi.classify on small specs."""
import copy
import json

import pytest

from angon.contracts import check as ck
from angon.contracts.openapi import classify
from angon.contracts.registry import Contract

REF = "#/components/schemas/"

BASE = {
    "paths": {
        "/items": {
            "get": {"operationId": "list", "parameters": [{"name": "q", "in": "query", "schema": {"type": "string"}}],
                    "responses": {"200": {"content": {"application/json": {"schema": {"$ref": REF + "ItemList"}}}}}},
            "post": {"operationId": "create",
                     "requestBody": {"content": {"application/json": {"schema": {"$ref": REF + "NewItem"}}}},
                     "responses": {"200": {"content": {"application/json": {"schema": {"$ref": REF + "Item"}}}}}},
        },
        "/items/{id}": {
            "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "get": {"operationId": "get", "responses": {"200": {"content": {"application/json": {
                "schema": {"$ref": REF + "Item"}}}}}},
        },
    },
    "components": {"schemas": {
        "Item": {"type": "object", "required": ["id", "name"],
                 "properties": {"id": {"type": "integer"}, "name": {"type": "string"}, "note": {"type": "string"}}},
        "ItemList": {"type": "array", "items": {"$ref": REF + "Item"}},
        "NewItem": {"type": "object", "required": ["name"],
                    "properties": {"name": {"type": "string"}, "tags": {"$ref": REF + "Tags"}}},
        "Tags": {"type": "object", "properties": {"main": {"type": "string"}}},
    }},
}


def changed(edit):
    new = copy.deepcopy(BASE)
    edit(new)
    return classify(BASE, new)


def schemas(spec):
    return spec["components"]["schemas"]


def test_equal_specs_are_no_change():
    assert classify(BASE, copy.deepcopy(BASE)) == (None, [])


def test_description_only_is_additive():
    kind, rows = changed(lambda s: s["paths"]["/items"]["get"].update(description="lists"))
    assert kind == "additive" and rows == [("additive", "no operation or schema change (descriptions, metadata)")]


@pytest.mark.parametrize("edit, row", [
    (lambda s: s["paths"].update({"/tags": {"get": {"responses": {"200": {}}}}}), "operation GET /tags added"),
    (lambda s: s["paths"]["/items"]["get"]["parameters"].append({"name": "page", "in": "query"}),
     "GET /items: optional parameter query page added"),
    (lambda s: s["paths"]["/items"]["get"].pop("parameters"), "GET /items: optional parameter query q removed"),
    (lambda s: schemas(s).update(Extra={"type": "object"}), "schema Extra added"),
    (lambda s: schemas(s)["NewItem"]["properties"].update(color={"type": "string"}),
     "NewItem.color: optional property added"),
    (lambda s: (schemas(s)["Item"]["properties"].update(sku={"type": "string"}),
                schemas(s)["Item"]["required"].append("sku")), "Item.sku: new required property (response only)"),
    (lambda s: schemas(s)["Item"]["properties"].pop("note"), "Item.note: optional property removed"),
])
def test_additive_changes(edit, row):
    assert changed(edit) == ("additive", [("additive", row)])


@pytest.mark.parametrize("edit, row", [
    (lambda s: s["paths"]["/items/{id}"].pop("get"), "operation GET /items/{id} removed"),
    (lambda s: s["paths"]["/items"]["get"]["parameters"].append(
        {"name": "page", "in": "query", "required": True}), "GET /items: required parameter query page added"),
    (lambda s: s["paths"]["/items/{id}"].pop("parameters"), "GET /items/{id}: required parameter path id removed"),
    (lambda s: s["paths"]["/items/{id}"]["parameters"][0].update(schema={"type": "string"}),
     "GET /items/{id}: required parameter path id schema changed"),
    (lambda s: s["paths"]["/items"]["get"]["parameters"][0].update(required=True),
     "GET /items: required parameter query q added"),
    (lambda s: schemas(s).pop("Tags"), "schema Tags removed"),
    (lambda s: schemas(s)["Item"]["required"].remove("name"), "Item.name: removed from required"),
    (lambda s: schemas(s)["Item"]["properties"]["id"].update(type="string"), "Item.id: type integer -> string"),
    (lambda s: schemas(s)["Item"]["properties"]["name"].update(format="email"), "Item.name: format - -> email"),
    (lambda s: schemas(s)["NewItem"]["properties"]["tags"].update({"$ref": REF + "Item"}),
     f"NewItem.tags: $ref {REF}Tags -> {REF}Item"),
    (lambda s: schemas(s)["ItemList"].update(type="object"), "ItemList: type array -> object"),
    (lambda s: (schemas(s)["NewItem"]["properties"].update(price={"type": "number"}),
                schemas(s)["NewItem"]["required"].append("price")), "NewItem.price: new required property (request)"),
    (lambda s: schemas(s)["Tags"].update(required=["main"]), "Tags.main: new required property (request)"),
])
def test_breaking_changes(edit, row):
    assert changed(edit) == ("breaking", [("breaking", row)])


def test_schema_reachable_from_a_parameter_is_request():
    new = copy.deepcopy(BASE)
    new["paths"]["/items"]["get"]["parameters"][0]["schema"] = {"$ref": REF + "Tags"}
    schemas(new)["NewItem"]["properties"].pop("tags")  # Tags is now reachable only from the query parameter
    old = copy.deepcopy(new)
    schemas(new)["Tags"]["required"] = ["main"]
    assert classify(old, new) == ("breaking", [("breaking", "Tags.main: new required property (request)")])


def test_mixed_change_is_breaking_and_lists_every_row():
    def edit(s):
        s["paths"].update({"/tags": {"get": {"responses": {"200": {}}}}})
        s["paths"]["/items/{id}"].pop("get")
    kind, rows = changed(edit)
    assert kind == "breaking"
    assert rows == [("breaking", "operation GET /items/{id} removed"), ("additive", "operation GET /tags added")]


# --- source_change (the seam of the task check) --------------------------------------------------------------

def contract(type_):
    return Contract(id="items", type=type_, provider="api", source="openapi.json")


def test_source_change_classifies_openapi_and_file():
    old = json.dumps(BASE).encode()
    grown = copy.deepcopy(BASE)
    grown["paths"]["/tags"] = {"get": {"responses": {"200": {}}}}
    assert ck.source_change(contract("openapi"), old, old) is None
    assert ck.source_change(contract("openapi"), old, json.dumps(grown).encode()) == "additive"
    assert ck.source_change(contract("openapi"), json.dumps(grown).encode(), old) == "breaking"
    assert ck.source_change(contract("openapi"), old, json.dumps(BASE, indent=2).encode()) == "additive"
    assert ck.source_change(contract("file"), b"a", b"a") is None
    assert ck.source_change(contract("file"), b"a", b"ab") == "breaking"
