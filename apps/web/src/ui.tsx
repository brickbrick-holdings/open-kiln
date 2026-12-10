import {
  createContext,
  Children,
  cloneElement,
  isValidElement,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from "react";
import type { ButtonHTMLAttributes, ReactNode, FormEvent } from "react";
import {
  ArrowDown,
  ArrowUp,
  Trash2,
  ChevronRight,
  FileSearch,
  RefreshCw,
  X,
} from "lucide-react";
import {
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
} from "@tanstack/react-table";
import type { ColumnDef, SortingState } from "@tanstack/react-table";
import { api, asError, short, valueText } from "./api";
import { ErrorBanner } from "./ErrorBanner";
import type { Row, Workspace } from "./api";

export type AppState = {
  workspace: Workspace;
  error?: Error | null;
  version: number;
  busy: boolean;
  perform: <T>(
    work: () => Promise<T>,
    success?: string,
  ) => Promise<T | undefined>;
  navigate: (path: string) => void;
  inspect: (row: Row, title?: string) => void;
};
export const AppContext = createContext<AppState>(null!);
export const useApp = () => useContext(AppContext);
export function useResource<T>(path: string | null) {
  const { version } = useApp();
  const [retry, setRetry] = useState(0);
  const requestKey = JSON.stringify([path, version, retry]);
  const [result, setResult] = useState<{
    key: string;
    data: T | null;
    error: Error | null;
  } | null>(null);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    api<T>(path, { signal: controller.signal }).then(
      (data) => {
        if (!controller.signal.aborted)
          setResult({ key: requestKey, data, error: null });
      },
      (error) => {
        if (!controller.signal.aborted)
          setResult({ key: requestKey, data: null, error: asError(error) });
      },
    );
    return () => controller.abort();
  }, [path, requestKey]);
  const current = result?.key === requestKey ? result : null;
  return {
    data: current?.data ?? null,
    error: current?.error ?? null,
    loading: !!path && !current,
    reload: () => setRetry((v) => v + 1),
  };
}
export function Field({
  label,
  hint,
  children,
  wide = false,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
  wide?: boolean;
}) {
  const id = useId();
  return (
    <label className={`field ${wide ? "wide" : ""}`}>
      <span>{label}</span>
      {Children.map(children, (child) => {
        if (!isValidElement<{
          "aria-label"?: string;
          "aria-describedby"?: string;
          "data-kiln-action"?: string;
        }>(child) || typeof child.type !== "string"
          || !["input", "select", "textarea"].includes(child.type)) return child;
        return cloneElement(child, {
          "aria-label": child.props["aria-label"] ?? label,
          "aria-describedby": [child.props["aria-describedby"], hint ? id : null]
            .filter(Boolean).join(" ") || undefined,
          "data-kiln-action": child.props["data-kiln-action"] ?? "edit-field",
        });
      })}
      {hint && <small id={id}>{hint}</small>}
    </label>
  );
}
export function Form({
  children,
  onSubmit,
  className = "",
}: {
  children: ReactNode;
  onSubmit: () => void;
  className?: string;
}) {
  return (
    <form
      className={className}
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        onSubmit();
      }}
    >
      {children}
    </form>
  );
}
export function Button({
  children,
  kind = "",
  className = "",
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { kind?: string }) {
  return (
    <button
      className={`button ${kind} ${className}`.trim()}
      type={type}
      {...props}
    >
      {children}
    </button>
  );
}
export function Empty({
  title,
  children,
  action,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <FileSearch size={24} strokeWidth={1.4} />
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}
export function ResourceState({
  loading,
  error,
  retry,
}: {
  loading: boolean;
  error?: Error | string | null;
  retry?: () => void;
}) {
  if (error)
    return (
      <ErrorBanner error={error}>
        {retry && (
          <Button aria-label="Retry" data-kiln-action="retry" onClick={retry}>
            <RefreshCw size={14} /> Retry
          </Button>
        )}
      </ErrorBanner>
    );
  return loading ? (
    <div className="skeleton" role="status">
      <span>Loading workspace data…</span>
      <i />
      <i />
      <i />
    </div>
  ) : null;
}
export function Heading({
  title,
  children,
}: {
  title: string;
  children?: ReactNode;
  meta?: ReactNode;
}) {
  return (
    <header className="page-heading">
      <div>
        <h1>{title}</h1>
      </div>
      <div className="actions">{children}</div>
    </header>
  );
}
export function Section({
  title,
  children,
  actions,
  className = "",
}: {
  title: string;
  children: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <section className={`section ${className}`}>
      <div className="section-head">
        <h2>{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}
export function Tabs({
  items,
  value,
  onChange,
}: {
  items: string[];
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <div className="tabs" role="tablist" aria-label={items.join(" / ")}>
      {items.map((t) => (
        <button
          role="tab"
          aria-label={t}
          data-kiln-action="select-tab"
          tabIndex={t === value ? 0 : -1}
          onKeyDown={(event) => {
            const index = items.indexOf(t);
            const targets: Record<string, number> = {
              ArrowLeft: (index + items.length - 1) % items.length,
              ArrowRight: (index + 1) % items.length,
              Home: 0,
              End: items.length - 1,
            };
            if (!Object.hasOwn(targets, event.key)) return;
            event.preventDefault();
            const next = targets[event.key];
            onChange(items[next]);
            event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>(
              '[role="tab"]',
            )[next]?.focus();
          }}
          aria-selected={value === t}
          key={t}
          onClick={() => onChange(t)}
          className={t === value ? "active" : ""}
        >
          {t}
        </button>
      ))}
    </div>
  );
}
export function Status({ value }: { value: string }) {
  return (
    <span
      className={`status ${value === "failed" ? "failed" : value === "completed" ? "completed" : ""}`}
    >
      <i />
      {value}
    </span>
  );
}
export function Json({
  value,
  label = "Inspect JSON",
}: {
  value: unknown;
  label?: string;
}) {
  return (
    <details className="json-details">
      <summary>{label}</summary>
      <pre>{JSON.stringify(value, null, 2)}</pre>
    </details>
  );
}
export function DataTable({
  rows,
  onRow,
  columnTypes,
  offset = 0,
  label = "Data preview",
}: {
  rows: Row[];
  columnTypes?: Record<string, string>;
  offset?: number;
  onRow?: (row: Row) => void;
  label?: string;
}) {
  const { inspect } = useApp();
  const [sorting, setSorting] = useState<SortingState>([]);
  const keys = useMemo(
    () =>
      Array.from(new Set(rows.flatMap((r) => Object.keys(r)))).filter(
        (k) => k !== "_lineage",
      ),
    [rows],
  );
  const columns = useMemo<ColumnDef<Row>[]>(
    () =>
      keys.map((key) => ({
        id: key,
        accessorFn: (row: Row) => row[key],
        header: key,
        cell: (info) => (
          <span
            className={typeof info.getValue() === "number" ? "numeric" : ""}
            title={valueText(info.getValue())}
          >
            {valueText(info.getValue())}
          </span>
        ),
      })),
    [keys],
  );
  const table = useReactTable({
    data: rows,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });
  if (!rows.length)
    return (
      <Empty title="No matching rows">
        Change the filter or bring data into this workspace.
      </Empty>
    );
  return (
    <div className="table-region" tabIndex={0} role="region" aria-label={label}>
      <table aria-label={label} data-kiln-entity="data-table">
        <thead>
          {table.getHeaderGroups().map((group) => (
            <tr key={group.id} aria-label="Column headings" data-kiln-entity="table-header">
              <th className="row-number">Row</th>
              {group.headers.map((header) => (
                <th key={header.id} aria-sort={header.column.getIsSorted() === "asc" ? "ascending" : header.column.getIsSorted() === "desc" ? "descending" : "none"}>
                  <button
                    data-kiln-action="sort-column"
                    aria-label={`Sort by ${header.id}`}
                    className="sort-header"
                    onClick={header.column.getToggleSortingHandler()}
                  >
                    {flexRender(
                      header.column.columnDef.header,
                      header.getContext(),
                    )}
                    {columnTypes?.[header.id] && (
                      <small className="column-type">
                        {columnTypes[header.id]}
                      </small>
                    )}
                    {header.column.getIsSorted() === "asc" ? (
                      <ArrowUp size={12} />
                    ) : header.column.getIsSorted() === "desc" ? (
                      <ArrowDown size={12} />
                    ) : null}
                  </button>
                </th>
              ))}
              <th>Inspect</th>
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => (
            <tr
              key={row.id}
              data-kiln-entity="record"
              data-kiln-row={offset + row.index + 1}
              aria-label={`Row ${offset + row.index + 1}`}
              onClick={() =>
                onRow ? onRow(row.original) : inspect(row.original)
              }
            >
              <td className="row-number">{offset + row.index + 1}</td>
              {row.getVisibleCells().map((cell) => (
                <td key={cell.id}>
                  {flexRender(cell.column.columnDef.cell, cell.getContext())}
                </td>
              ))}
              <td>
                <button
                  className="inspect-button"
                  aria-label={`Inspect row ${offset + row.index + 1}`}
                  data-kiln-action="inspect-row"
                  onClick={(e) => {
                    e.stopPropagation();
                    onRow ? onRow(row.original) : inspect(row.original);
                  }}
                >
                  <ChevronRight size={16} />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
export function Inspector({
  row,
  title,
  onClose,
}: {
  row: Row;
  title: string;
  onClose: () => void;
}) {
  const close = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    close.current?.focus();
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onClose]);
  return (
    <aside className="global-inspector" aria-label="Record inspector">
      <div className="section-head">
        <h2>{title}</h2>
        <button
          data-kiln-action="close-inspector"
          className="icon-button"
          ref={close}
          aria-label="Close inspector"
          onClick={onClose}
        >
          <X size={18} />
        </button>
      </div>
      <dl className="record-fields">
        {Object.entries(row)
          .filter(([k]) => k !== "_lineage")
          .map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{valueText(v)}</dd>
            </div>
          ))}
      </dl>
      <Section title="Row lineage">
        {row._lineage ? (
          <pre>{JSON.stringify(row._lineage, null, 2)}</pre>
        ) : (
          <p className="muted">
            No provenance references were returned for this row.
          </p>
        )}
      </Section>
    </aside>
  );
}
export function Collection({
  title,
  items,
  selected,
  onSelect,
  empty,
  children,
}: {
  title: string;
  items: { id: string; name: string; detail?: ReactNode }[];
  selected: string;
  onSelect: (id: string) => void;
  empty: string;
  children?: ReactNode;
}) {
  return (
    <aside className="collection" aria-label={title} data-kiln-entity="collection">
      <div className="collection-heading">
        <h2>{title}</h2>
        <span className="count">{items.length}</span>
      </div>
      {children}
      <div className="collection-items">
        {items.map((item) => (
          <button
            key={item.id}
            data-kiln-entity="collection-item"
            data-kiln-id={item.id}
            data-kiln-action="select-item"
            aria-label={item.name}
            aria-pressed={item.id === selected}
            onClick={() => onSelect(item.id)}
            className={`collection-item ${item.id === selected ? "selected" : ""}`}
          >
            <strong>{item.name}</strong>
            <span>{item.detail ?? short(item.id)}</span>
          </button>
        ))}
        {!items.length && <p className="collection-empty">{empty}</p>}
      </div>
    </aside>
  );
}
export function KeyValueFields({
  values,
  onChange,
}: {
  values: Row;
  onChange: (v: Row) => void;
}) {
  return (
    <div className="property-values">
      {Object.entries(values).map(([key, value]) => (
        <Field label={key} key={key}>
          <input
            value={valueText(value) === "null" ? "" : valueText(value)}
            onChange={(e) => onChange({ ...values, [key]: e.target.value })}
          />
        </Field>
      ))}
    </div>
  );
}
export function parseValue(text: string) {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export function DeleteButton({
  path,
  name,
  onDeleted,
}: {
  path: string;
  name: string;
  onDeleted?: () => void;
}) {
  const { perform, busy } = useApp();
  const [confirm, setConfirm] = useState(false);
  useEffect(() => setConfirm(false), [path]);
  if (!confirm)
    return (
      <Button
        aria-label="Delete"
        data-kiln-action="delete"
        title={`Delete ${name}`}
        onClick={() => setConfirm(true)}
        disabled={busy}
      >
        <Trash2 size={13} /> Delete
      </Button>
    );
  return (
    <span className="delete-confirm">
      <span>Delete {name}?</span>
      <Button aria-label="Keep" data-kiln-action="keep" onClick={() => setConfirm(false)}>Keep</Button>
      <Button
        aria-label="Confirm delete"
        data-kiln-action="confirm-delete"
        kind="danger"
        disabled={busy}
        onClick={async () => {
          const done = await perform(async () => {
            await api(path, { method: "DELETE" });
            return true;
          }, `Deleted ${name}`);
          if (done) {
            setConfirm(false);
            onDeleted?.();
          }
        }}
      >
        Confirm delete
      </Button>
    </span>
  );
}

export function Dialog({
  title,
  children,
  onClose,
  className = "",
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  className?: string;
}) {
  const { error } = useApp();
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    node?.querySelector<HTMLElement>("[data-dialog-focus]")?.focus();
    return () => {
      node?.close();
    };
  }, []);
  return (
    <dialog
      ref={dialog}
      data-kiln-entity="dialog"
      aria-label={title}
      className={`workbench-dialog ${className}`}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <header className="dialog-head">
        <h2 id={titleId}>{title}</h2>
        <button
          data-kiln-action="close"
          className="icon-button"
          aria-label={`Close ${title}`}
          onClick={onClose}
        >
          <X size={16} />
        </button>
      </header>
      <div className="dialog-body">
        {error && <ErrorBanner error={error} />}
        {children}
      </div>
    </dialog>
  );
}
