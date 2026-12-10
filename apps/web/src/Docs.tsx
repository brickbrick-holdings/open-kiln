import { useEffect, useRef, useState, type MouseEvent } from "react";
import { BookOpen, Copy, FileText } from "lucide-react";
import Markdown from "react-markdown";
import { asError, getApiOrigin } from "./api";
import { ErrorBanner } from "./ErrorBanner";
import { useApp } from "./ui";
import "./docs.css";

export const topics = [
  ["quickstart", "Quickstart"],
  ["bronze-to-silver", "Bronze to Silver"],
  ["ontology", "Ontology"],
  ["workflows", "Workflows"],
  ["mcp", "Model Context Protocol"],
  ["self-hosting", "Self-hosting"],
  ["export", "Workflow export"],
  ["api", "API reference"],
] as const;

function navigateLink(
  event: MouseEvent<HTMLAnchorElement>,
  navigate: (path: string) => void,
) {
  if (
    event.button !== 0 ||
    event.ctrlKey ||
    event.metaKey ||
    event.altKey ||
    event.shiftKey
  )
    return;
  event.preventDefault();
  navigate(event.currentTarget.pathname);
}

export function DocsArticle({
  markdown,
  navigate,
}: {
  markdown: string;
  navigate: (path: string) => void;
}) {
  return (
    <Markdown
      components={{
        a: ({ href, children, title }) => {
          const match = href?.match(/^(?:\/docs\/|\.\/)?([a-z-]+)\.md$/);
          const topic = topics.find(([slug]) => slug === match?.[1]);
          if (topic)
            return (
              <a
                href={"/docs/" + topic[0]}
                title={title}
                onClick={(e) => navigateLink(e, navigate)}
              >
                {children}
              </a>
            );
          return (
            <a href={href} title={title}>
              {children}
            </a>
          );
        },
      }}
    >
      {markdown}
    </Markdown>
  );
}

export default function Docs({ slug }: { slug: string }) {
  const { navigate } = useApp();
  const topic = topics.find(([id]) => id === slug);
  const sourceUrl = topic
    ? getApiOrigin().replace(/\/$/, "") + "/docs/" + topic[0] + ".md"
    : null;
  const [source, setSource] = useState<string | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [retry, setRetry] = useState(0);
  const [copyStatus, setCopyStatus] = useState("");
  const article = useRef<HTMLElement>(null);

  useEffect(() => {
    const original = document.title;
    document.title = (topic?.[1] ?? "Page not found") + " · Open Kiln Docs";
    return () => { document.title = original; };
  }, [topic]);

  useEffect(() => {
    if (source !== null && document.activeElement === document.body) {
      article.current?.focus({ preventScroll: true });
    }
  }, [source]);

  useEffect(() => {
    if (!sourceUrl) return;
    setSource(null);
    setError(null);
    setCopyStatus("");
    const controller = new AbortController();
    async function read(url: string) {
      try {
        const response = await fetch(url, {
          signal: controller.signal,
          headers: { Accept: "text/markdown, text/plain" },
        });
        if (!response.ok)
          throw new Error(
            "Could not load this page (HTTP " + response.status + ").",
          );
        if (response.headers.get("content-type")?.includes("text/html")) {
          throw new Error("The engine did not return a Markdown page.");
        }
        const markdown = await response.text();
        if (!controller.signal.aborted) setSource(markdown);
      } catch (e) {
        if (!controller.signal.aborted) setError(asError(e));
      }
    }
    void read(sourceUrl);
    return () => controller.abort();
  }, [sourceUrl, retry]);

  async function copy() {
    if (source === null) return;
    try {
      await navigator.clipboard.writeText(source);
      setCopyStatus("Markdown copied.");
    } catch {
      setCopyStatus(
        "Clipboard unavailable. Open the Markdown source to copy it.",
      );
    }
  }

  return (
    <div className="docs-layout">
      <nav className="docs-nav" aria-label="Documentation pages">
        <h2>
          <BookOpen size={15} aria-hidden="true" /> Documentation
        </h2>
        <ul>
          {topics.map(([id, label]) => (
            <li key={id}>
              <a
                href={"/docs/" + id}
                aria-current={id === slug ? "page" : undefined}
                data-kiln-action="open-doc-page"
                aria-label={label}
                data-kiln-entity={id}
                onClick={(e) => navigateLink(e, navigate)}
              >
                {label}
              </a>
            </li>
          ))}
        </ul>
      </nav>
      <div className="docs-page">
        {topic && sourceUrl ? (
          <>
            <div className="docs-actions">
              <a
                aria-label="Markdown source"
                href={sourceUrl}
                data-kiln-action="read-raw-markdown"
              >
                <FileText size={14} aria-hidden="true" />
                Markdown source
              </a>
              <button
                aria-label="Copy as Markdown"
                type="button"
                className="button"
                data-kiln-action="copy-markdown"
                disabled={source === null}
                onClick={() => void copy()}
              >
                <Copy size={14} aria-hidden="true" />
                Copy as Markdown
              </button>
              <span role="status">{copyStatus}</span>
            </div>
            {error ? (
              <ErrorBanner error={error}>
                <button
                  aria-label="Retry"
                  type="button"
                  className="button"
                  data-kiln-action="retry-docs"
                  onClick={() => {
                    setError(null);
                    setRetry((v) => v + 1);
                  }}
                >
                  Retry
                </button>
              </ErrorBanner>
            ) : source === null ? (
              <p role="status">Loading documentation…</p>
            ) : (
              <article ref={article} className="docs-article" aria-label={topic[1]} tabIndex={-1}>
                <DocsArticle markdown={source} navigate={navigate} />
              </article>
            )}
          </>
        ) : (
          <article className="docs-article">
            <h1>Page not found</h1>
            <p>Choose a page from the documentation index.</p>
          </article>
        )}
      </div>
    </div>
  );
}
