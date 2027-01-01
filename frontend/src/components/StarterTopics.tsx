import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { Topic } from "../lib/types";

export default function StarterTopics({ onAsk }: { onAsk: (question: string) => void }) {
  const [topics, setTopics] = useState<Topic[]>([]);
  const [expanded, setExpanded] = useState(false);
  useEffect(() => {
    let active = true;
    api.topics().then(items => { if (active) setTopics(items); }).catch(() => {
      // Discovery is optional. The composer still works if the library is unavailable.
    });
    return () => { active = false; };
  }, []);
  if (!topics.length) return null;
  return (
    <section className="starters" aria-label="Starter topics">
      <h2>Start with a topic</h2>
      <div>
        {(expanded ? topics : topics.slice(0, 6)).map((topic, i) => (
          <button key={i} type="button" title={topic.summary} onClick={() => onAsk(topic.prompt)}>
            {topic.title}
          </button>
        ))}
      </div>
      {topics.length > 6 && (
        <button className="linkbtn" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? "Show fewer" : "Show all topics"}
        </button>
      )}
    </section>
  );
}
