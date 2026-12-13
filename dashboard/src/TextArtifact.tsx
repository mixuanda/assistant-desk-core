import { useState } from "react";
import { Download } from "lucide-react";
import { CopyText, ErrorLine } from "./ui";

export function DeliveryFormat({
  prefix,
  adapter,
}: {
  prefix: string;
  adapter?: string;
}) {
  if (adapter === "external") {
    return (
      <small>
        The executor must return an immutable reference to the merged artifact
        and integration evidence.
      </small>
    );
  }
  return (
    <div className="stack notice">
      <label className="check">
        <input
          key={adapter || "auto"}
          type="checkbox"
          required={!!adapter}
          name={prefix + "text_artifact"}
        />
        The final text itself is the integrated delivery
      </label>
      <small>
        {adapter
          ? "This worker delivers text. "
          : "Select this to route to a text worker. "}
        Reviewers can save the recorded UTF-8 text and check its SHA-256. For
        software builds or files, choose an external executor that reports the
        artifact.
      </small>
    </div>
  );
}

export function TextArtifact({ material }: { material?: object }) {
  const [error, fail] = useState("");
  const proof = material as
    | { text_artifact?: boolean; artifact?: string; result?: { text?: string } }
    | undefined;
  const text = proof?.result?.text;
  const tag = proof?.artifact;
  if (
    !proof?.text_artifact ||
    !tag ||
    typeof text !== "string" ||
    !/^text-sha256:[a-f0-9]{64}$/.test(tag)
  )
    return null;
  const expected = tag.slice("text-sha256:".length);
  async function save(contents: string) {
    fail("");
    try {
      const bytes = new TextEncoder().encode(contents);
      if (window.crypto?.subtle) {
        const hash = await window.crypto.subtle.digest("SHA-256", bytes);
        const hex = Array.from(new Uint8Array(hash), (b) =>
          b.toString(16).padStart(2, "0"),
        ).join("");
        if (hex !== expected) {
          fail(
            "The text differs from the recorded digest. Review this revision again.",
          );
          return;
        }
      }
      const uri = URL.createObjectURL(
        new Blob([bytes], { type: "text/plain;charset=utf-8" }),
      );
      try {
        const anchor = document.createElement("a");
        anchor.href = uri;
        anchor.download = "delivery-" + expected.slice(0, 12) + ".txt";
        anchor.click();
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(uri), 1000);
      }
    } catch {
      fail(
        "Could not prepare the file. Check the text and digest on this revision.",
      );
    }
  }
  return (
    <div className="stack">
      <b>Integrated text · SHA-256</b>
      <CopyText text={expected} />
      <pre>{text}</pre>
      <div className="actions">
        <button type="button" onClick={() => save(text)}>
          <Download size={15} />
          Download text
        </button>
      </div>
      <small>
        Recorded UTF-8 after redaction. Compare this digest with the downloaded
        file and check the acceptance criteria separately.
      </small>
      <ErrorLine text={error} />
    </div>
  );
}
