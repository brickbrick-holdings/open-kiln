# Supply chain from Bronze to Silver

From the repository root, run `python examples/load.py supply-chain-bronze-silver` and select **Supply chain - Bronze to Silver**. For another engine or a protected instance, see the [loader options](../README.md).

1. In **Data**, open **Suppliers - Bronze**. The six rows in `suppliers.csv` include two older supplier records with repeated IDs and a shipment with a missing ID. The four rows in `factories.csv` have unique factory IDs.
2. In **Runs**, open **Clean and publish suppliers**. The loader ran this workflow once. Its first step keeps the latest `updated_at` per `supplier_id`. Inspect **Suppliers - Quarantine** for two `duplicate_key` rows and one `null_key` row, including their source lineage.
3. The write step replaces **Suppliers - Silver** with three unique suppliers. Inspect `SUP-01` to find **Cinder Works Cooperative**, its updated name. Running the saved workflow again rebuilds the same register.
4. In **Ontology**, open the **Supplier** object type backed by the Silver dataset. Follow **Supplier factories** from `SUP-01` to **North Kiln** and **Canal Press**. The **Supplier register** table in Apps reads this same projection.
