import { useState } from "react";
import { Copy } from "lucide-react";
import { getApiOrigin, getMcpExecutable, sessionHasToken } from "./api";
import { Button, Field, Form, Tabs } from "./ui";

export function EngineConnection({
  apply,
}: {
  apply: (origin: string, token: string) => void;
}) {
  const [origin, setOrigin] = useState(getApiOrigin());
  const [token, setToken] = useState("");
  return (
    <details className="engine-connection">
      <summary>Engine connection</summary>
      <Form
        onSubmit={() => {
          apply(origin, token);
          setToken("");
        }}
      >
        <Field label="Engine origin">
          <input
            type="url"
            value={origin}
            onChange={(e) => setOrigin(e.target.value)}
            placeholder="Same origin"
          />
        </Field>
        <Field label="Session token">
          <input
            type="password"
            value={token}
            autoComplete="off"
            onChange={(e) => setToken(e.target.value)}
          />
        </Field>
        <Button aria-label="Connect" data-kiln-action="connect" type="submit">Connect</Button>
      </Form>
    </details>
  );
}

export function McpConnect({ workspaceId }: { workspaceId: string }) {
  const [client, setClient] = useState("Claude Desktop");
  const [notice, setNotice] = useState("");
  const [python, setPython] = useState("python");
  const executable = getMcpExecutable();
  const endpoint = new URL("/mcp", getApiOrigin() || window.location.origin);
  endpoint.searchParams.set("workspace", workspaceId);
  const authenticated = sessionHasToken();
  const bridge = {
    command: executable || python,
    args: executable
      ? ["--mcp-stdio", "--desktop", "--workspace", workspaceId]
      : [
          "-m",
          "open_kiln.mcp_server",
          "--workspace",
          workspaceId,
          "--url",
          endpoint.origin + "/mcp",
        ],
  };
  const name = "open-kiln";
  const config =
    client === "Codex"
      ? "[mcp_servers.open-kiln]\n" +
        (executable
          ? "command = " +
            JSON.stringify(bridge.command) +
            "\nargs = " +
            JSON.stringify(bridge.args)
          : "url = " +
            JSON.stringify(endpoint.href) +
            (authenticated ? '\nbearer_token_env_var = "OPEN_KILN_TOKEN"' : ""))
      : JSON.stringify(
          {
            mcpServers: {
              [name]:
                client === "Cursor" && !executable
                  ? {
                      url: endpoint.href,
                      ...(authenticated
                        ? {
                            headers: {
                              Authorization: "Bearer ${env:OPEN_KILN_TOKEN}",
                            },
                          }
                        : {}),
                    }
                  : bridge,
            },
          },
          null,
          2,
        );
  return (
    <>
      <Tabs
        items={["Claude Desktop", "Cursor", "Codex"]}
        value={client}
        onChange={(v) => {
          setClient(v);
          setNotice("");
        }}
      />
      <div className="dialog-content">
        {!executable && client === "Claude Desktop" && (
          <Field label="Python with Open Kiln installed">
            <input
              value={python}
              onChange={(e) => setPython(e.target.value)}
              placeholder="/absolute/path/to/python"
            />
          </Field>
        )}
        <p className="config-file">
          <code>
            {client === "Claude Desktop"
              ? "claude_desktop_config.json"
              : client === "Cursor"
                ? ".cursor/mcp.json"
                : "~/.codex/config.toml"}
          </code>
        </p>
        <pre tabIndex={0} aria-label="MCP configuration">
          {config}
        </pre>
        {authenticated && !executable && (
          <p className="field-hint">
            Set OPEN_KILN_TOKEN in your client’s environment before connecting.
          </p>
        )}
        <div className="actions">
          <Button
            aria-label="Copy configuration"
            data-kiln-action="copy-configuration"
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(config);
                setNotice("Copied");
                window.dispatchEvent(new CustomEvent("open-kiln:mcp-config-copied", { detail: { workspaceId } }));
              } catch {
                setNotice(
                  "Clipboard unavailable. Select and copy the configuration above.",
                );
              }
            }}
          >
            <Copy size={14} /> Copy configuration
          </Button>
          <span role="status">{notice}</span>
        </div>
      </div>
    </>
  );
}
