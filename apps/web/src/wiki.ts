import GithubSlugger from "github-slugger";
import { fromMarkdown } from "mdast-util-from-markdown";
import { toString } from "mdast-util-to-string";

export const groups = [
  {
    name: "Guides",
    pages: [
      ["quickstart", "Quickstart"],
      ["bronze-to-silver", "Bronze to Silver"],
      ["ontology", "Ontology"],
      ["workflows", "Workflows"],
    ],
  },
  {
    name: "Worked tutorials",
    pages: [
      [
        "tutorials/invoice-po-reconciliation",
        "Invoice and purchase order reconciliation",
      ],
      ["tutorials/agency-ops-hub", "Agency operations hub"],
    ],
  },
  {
    name: "Reference",
    pages: [
      ["mcp", "Model Context Protocol"],
      ["self-hosting", "Self-hosting"],
      ["export", "Workflow export"],
      ["api", "API reference"],
    ],
  },
];
export const topics = groups.flatMap((group) => group.pages);

export function indexMarkdown(source: string) {
  const slugger = new GithubSlugger();
  const headings: { id: string; title: string; depth: number; line: number }[] =
    [];
  const sections = [{ id: "", title: "", text: "" }];
  for (const node of fromMarkdown(source).children) {
    const value = toString(node).replace(/\s+/g, " ").trim();
    if (node.type === "heading") {
      const heading = {
        id: slugger.slug(value),
        title: value,
        depth: node.depth,
        line: node.position!.start.line,
      };
      headings.push(heading);
      if (node.depth <= 3)
        sections.push({ id: heading.id, title: value, text: "" });
    }
    sections[sections.length - 1].text += value + " ";
  }
  return { source, headings, sections };
}
export type WikiPage = ReturnType<typeof indexMarkdown>;

const pending = new Map<string, Promise<WikiPage>>();
export function readWiki(url: string) {
  const cached = pending.get(url);
  if (cached) return cached;
  const request = fetch(url, {
    headers: { Accept: "text/markdown, text/plain" },
  })
    .then(async (response) => {
      if (!response.ok)
        throw new Error(`Could not load this page (HTTP ${response.status}).`);
      if (response.headers.get("content-type")?.includes("text/html"))
        throw new Error("The engine did not return a Markdown page.");
      return indexMarkdown(await response.text());
    })
    .catch((error) => {
      pending.delete(url);
      throw error;
    });
  pending.set(url, request);
  return request;
}

export function searchWiki(
  pages: { slug: string; title: string; page: WikiPage }[],
  query: string,
) {
  const terms = [
    ...new Set(query.toLowerCase().trim().split(/\s+/).filter(Boolean)),
  ];
  if (!terms.length) return [];
  return pages
    .flatMap(({ slug, title, page }) => {
      const pageTitle = title.toLowerCase();
      const matches = page.sections
        .filter((section) => section.text.trim())
        .map((section) => {
          const heading = section.title.toLowerCase(),
            body = section.text.toLowerCase();
          const score = terms.reduce(
            (score, word) =>
              score +
              (heading.includes(word) ? 4 : pageTitle.includes(word) ? 3 : 1),
            0,
          );
          if (
            !terms.every(
              (word) => pageTitle.includes(word) || body.includes(word),
            )
          )
            return null;
          const offset = Math.max(
            0,
            body.indexOf(terms.find((word) => body.includes(word)) ?? "") - 28,
          );
          const snippet =
            (offset ? "…" : "") +
            section.text.slice(offset, offset + 110).trim() +
            (offset + 110 < body.trim().length ? "…" : "");
          return {
            slug,
            title,
            section: section.title,
            id: section.id,
            snippet,
            score,
          };
        })
        .filter((x) => x !== null);
      matches.sort((a, b) => b.score - a.score);
      return matches.slice(0, 1);
    })
    .sort((a, b) => b.score - a.score);
}
