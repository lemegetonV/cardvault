"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { call, errorMessage } from "@/lib/client/api";
import { ErrorState, Loading } from "@/components/states";
import type { HelpTopic } from "@/lib/client/types";

/** The Help centre: every help article, grouped by topic. The assistant answers from these. */
export default function HelpPage() {
  const [topics, setTopics] = useState<HelpTopic[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setTopics((await call<{ topics: HelpTopic[] }>("/api/help/articles")).topics);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section aria-labelledby="help-title">
      <h1 id="help-title">Help centre</h1>
      <p className="muted">
        Answers about your cards, the checkout wallet and payments. The support assistant
        (Help, bottom right) answers from these articles too.
      </p>
      {error ? (
        <ErrorState message={error} onRetry={load} />
      ) : topics === null ? (
        <Loading what="Loading help articles" />
      ) : (
        <div className="help-topics" data-testid="help-topics">
          {topics.map((t) => (
            <section key={t.title} className="card" aria-label={t.title} data-testid="help-topic">
              <h2>{t.title}</h2>
              <ul className="help-links">
                {t.articles.map((a) => (
                  <li key={a.article_id}>
                    <Link href={`/help/${a.article_id}`} data-testid={`help-link-${a.article_id}`}>
                      {a.title}
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
    </section>
  );
}
