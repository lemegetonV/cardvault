"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { call, errorMessage } from "@/lib/client/api";
import { HelpText } from "@/components/help-text";
import { ErrorState, Loading } from "@/components/states";
import type { HelpArticle } from "@/lib/client/types";

export default function HelpArticlePage() {
  const { id } = useParams<{ id: string }>();
  const [article, setArticle] = useState<HelpArticle | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setArticle(await call<HelpArticle>(`/api/help/articles/${encodeURIComponent(id)}`));
    } catch (err) {
      setError(errorMessage(err));
    }
  }, [id]);
  useEffect(() => {
    void load();
  }, [load]);

  return (
    <article className="help-article" aria-labelledby="help-article-title">
      <p>
        <Link href="/help" data-testid="help-back">
          ← Help centre
        </Link>
      </p>
      {error ? (
        <ErrorState message={error} onRetry={load} />
      ) : article === null ? (
        <Loading what="Loading the article" />
      ) : (
        <>
          <h1 id="help-article-title" data-testid="help-article-title">
            {article.title}
          </h1>
          {article.sections.map((s) => (
            <section key={s.heading} data-testid="help-section">
              <h2>{s.heading}</h2>
              <HelpText text={s.text} />
            </section>
          ))}
        </>
      )}
    </article>
  );
}
