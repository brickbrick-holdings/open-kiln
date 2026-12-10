# Bronze to Silver with supplier records

A delivery contains 154 supplier rows. Three earlier versions repeat business keys, and a shipment has no supplier ID. The desired register contains 150 suppliers. Retaining the four rejected rows makes it possible to explain every difference to the sender.

## Load and inspect the original delivery

From the repository root, with the engine running and its Python environment active, load the project. Select **Supply chain - Bronze to Silver** in the workbench. The loader uploads the two CSVs, saves and runs the cleaning workflow, then builds the ontology and view.

```shell
python examples/load.py supply-chain-bronze-silver
```

| Dataset | Rows | Why it exists |
| --- | ---: | --- |
| Suppliers - Bronze | 154 | The delivered `suppliers.csv`, including all earlier versions and the missing key. |
| Suppliers - Silver | 150 | One row per `supplier_id`, selected by the most recent `updated_at`. |
| Suppliers - Quarantine | 4 | The three older rows and one row without an ID, each with a reason and lineage. |
| Factories | 4 | Facilities from `factories.csv` that reference the Silver register. |

To rebuild manually, create a fresh workspace and upload the two CSVs in **Data** using **Separate datasets**. Use the names above. The supplier delivery has mixed identities, so leave the Bronze primary key unset. Give the factory dataset the key `factory_id`. Combine mode is useful when several files contain deliveries for the same Bronze dataset.

## Build the cleaning workflow

Choose **Suppliers - Bronze** as the workflow input. Add **Deduplicate**, then connect its output to **Write to dataset**. These are the actual node configurations in the example.

```json
[
  {"id":"latest_supplier","type":"deduplicate","label":"Keep the latest supplier","inputs":[],
   "config":{"key_columns":["supplier_id"],"keep":"latest_by_column","latest_by_column":"updated_at","quarantine_dataset_name":"Suppliers - Quarantine"}},
  {"id":"save_suppliers","type":"write_dataset","label":"Publish Silver","inputs":["latest_supplier"],
   "config":{"dataset_name":"Suppliers - Silver","mode":"replace","primary_key":"supplier_id"}}
]
```

The deduplicator compares the dates within each key. On equal ordering values it keeps the first matching row. In this feed the older `SUP-01`, `SUP-02` and `SUP-04` rows receive `duplicate_key`. The shipment with no ID receives `null_key`. A missing ordering value ranks below a present one. Keep ordering values consistently typed within a key.

## Preview, publish and inspect

On a fresh manual build, preview the workflow before the first run. The target impact describes 150 additions to Silver and four quarantined inputs. On the preloaded example the same Silver records already exist, so another preview reports 150 unchanged target rows. Quarantined counts describe rejected inputs even when the quarantine dataset already exists. Inspect the target's base revision before executing against changing data.

Run to materialize new immutable revisions. Inspect the two node receipts under **Runs**, and open **Suppliers - Quarantine** in Data. To verify the counts through the API, set `KILN_WORKSPACE` to the ID printed by the loader and run this in the SDK environment.

```python
import os
from collections import Counter
from open_kiln_sdk import OpenKiln

api = OpenKiln(os.getenv("KILN_URL", "http://127.0.0.1:8000"), os.getenv("OPEN_KILN_TOKEN"))
w = os.environ["KILN_WORKSPACE"]
datasets = {d["name"]: d for d in api.datasets(w)}
silver = api.dataset(w, datasets["Suppliers - Silver"]["id"], limit=200)["rows"]
rejected = api.dataset(w, datasets["Suppliers - Quarantine"]["id"])["rows"]
assert datasets["Suppliers - Bronze"]["row_count"] == 154
assert len(silver) == len({r["supplier_id"] for r in silver}) == 150
assert Counter(r["_quarantine_reason"] for r in rejected) == {"duplicate_key": 3, "null_key": 1}
print(rejected[0]["_lineage"])
```

## Map the clean business identity

Inspect the **Supplier** object type over Silver with `supplier_id` as its key and `updated_at` as a date. **Factory** uses `factory_id`. The exact 1:N **Supplier factories** link maps Supplier.`supplier_id` to Factory.`supplier_id`. Follow `SUP-01`, now **Cinder Works Cooperative**, to **North Kiln** and **Canal Press**. The **Supplier register** table reads the same projection. Under **Lineage**, select the Silver dataset to see which workflow supplies it and which object type and app consume it. [Ontology modeling](/docs/ontology.md)
