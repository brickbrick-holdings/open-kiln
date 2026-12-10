# Bronze to Silver

Keep your source deliveries in a Bronze dataset. In Data, choose separate datasets for independent files or combine files to append their rows. Check each file's outcome before retrying.

Add **Deduplicate** to a workflow. Set `key_columns` to the business key. Select first, last or latest by a column. For latest, use a sortable timestamp or numeric version. Set `quarantine_dataset_name` to retain rejected rows for inspection.

Connect **Write to dataset** to the deduplication step. Set `dataset_name` to a Silver dataset. Replace materializes a new revision; append adds rows; upsert merges on the selected primary key. Open the resulting dataset in Data and use its clean key in [Ontology](/docs/ontology.md).
