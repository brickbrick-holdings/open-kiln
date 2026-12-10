import type { ReactNode } from "react";
import { X } from "lucide-react";
import { offersUpgrade } from "./apiError";

export function ErrorBanner({
  error,
  onDismiss,
  children,
}: {
  error: Error | string;
  onDismiss?: () => void;
  children?: ReactNode;
}) {
  return (
    <div className="error-banner" role="alert">
      <span>{typeof error === "string" ? error : error.message}</span>
      {offersUpgrade(error) && (
        <button
          aria-label="Upgrade plan"
          className="button"
          type="button"
          data-kiln-action="open-billing"
          onClick={() =>
            window.dispatchEvent(new CustomEvent("open-kiln:open-billing"))
          }
        >
          Upgrade plan
        </button>
      )}
      {children}
      {onDismiss && (
        <button
          className="icon-button"
          type="button"
          aria-label="Dismiss error"
          data-kiln-action="dismiss-error"
          onClick={onDismiss}
        >
          <X size={15} />
        </button>
      )}
    </div>
  );
}
