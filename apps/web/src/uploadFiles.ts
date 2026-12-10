export type UploadMode = "separate" | "combine";
export type UploadProgress =
  | { status: "Queued" | "Uploading" | "Imported" }
  | { status: "Failed"; error: unknown };

export async function uploadFiles(
  files: File[],
  mode: UploadMode,
  datasetName: string,
  send: (form: FormData) => Promise<{ id: string }>,
  report: (index: number, progress: UploadProgress) => void,
): Promise<string | undefined> {
  let lastDatasetId: string | undefined;
  for (const [index, file] of files.entries()) {
    report(index, { status: "Uploading" });
    const form = new FormData();
    form.append("file", file);
    if (mode === "combine") {
      form.append("mode", "append");
      if (lastDatasetId) form.append("dataset_id", lastDatasetId);
      else if (datasetName.trim()) form.append("name", datasetName.trim());
    }
    try {
      const dataset = await send(form);
      lastDatasetId = dataset.id;
      report(index, { status: "Imported" });
    } catch (error) {
      report(index, { status: "Failed", error });
    }
  }
  return lastDatasetId;
}
