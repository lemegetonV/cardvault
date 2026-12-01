"use client";

import { Fragment } from "react";

/**
 * Renders a help-article section's plain text as React elements (never as HTML): blank
 * lines separate blocks, "- " starts a bullet, "1. " a numbered step, **text** is bold.
 */
function inline(text: string) {
  return text.split(/(\*\*[^*]+\*\*)/).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? (
      <strong key={i}>{part.slice(2, -2)}</strong>
    ) : (
      <Fragment key={i}>{part}</Fragment>
    ),
  );
}

export function HelpText({ text }: { text: string }) {
  return (
    <>
      {text.split(/\n\s*\n/).map((block, i) => {
        const rows = block.split("\n").map((r) => r.trim());
        if (rows.every((r) => r.startsWith("- "))) {
          return (
            <ul key={i}>
              {rows.map((r, j) => (
                <li key={j}>{inline(r.slice(2))}</li>
              ))}
            </ul>
          );
        }
        if (rows.every((r) => /^\d+\. /.test(r))) {
          return (
            <ol key={i}>
              {rows.map((r, j) => (
                <li key={j}>{inline(r.replace(/^\d+\. /, ""))}</li>
              ))}
            </ol>
          );
        }
        return <p key={i}>{inline(block)}</p>;
      })}
    </>
  );
}
