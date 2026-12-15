import type { ReactNode } from "react";

import { citationNumbers } from "@/lib/application-format";
import type { DocumentDetail, DraftSentence, InterviewQuestion } from "@/types/application";

/**
 * A draft's checked structure: every statement with the profile facts it rests on, numbered like footnotes.
 * Only what the server validated is shown; nothing is added here.
 */

const CATEGORY_TEXT: Record<InterviewQuestion["category"], string> = {
  technical: "Technical questions",
  role: "Questions about the role",
  behavioral: "Behavioural (HR) questions",
};

function Citations({ ids, numbers, anchor }: { ids: string[]; numbers: Map<string, number>; anchor: string }) {
  if (ids.length === 0) return null;
  return (
    <>
      {ids.map((id) => {
        const number = numbers.get(id);
        if (number === undefined) return null;
        return (
          <sup key={id} className="ml-0.5">
            <a
              href={`#${anchor}-${number}`}
              className="rounded px-0.5 text-[0.7rem] font-semibold text-blue-700 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
              aria-label={`Source ${number}`}
            >
              [{number}]
            </a>
          </sup>
        );
      })}
    </>
  );
}

function Statement({ item, numbers, anchor }: { item: DraftSentence; numbers: Map<string, number>; anchor: string }) {
  return (
    <span className={item.flags.includes("needs_input") ? "rounded bg-amber-100 px-0.5" : undefined}>
      {item.text}
      <Citations ids={item.fact_ids} numbers={numbers} anchor={anchor} />{" "}
    </span>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <h4 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">{title}</h4>
      <div className="mt-2">{children}</div>
    </div>
  );
}

export function DraftEvidence({ document }: { document: DocumentDetail }) {
  const content = document.content;
  if (!content) return null;
  const anchor = `src-${document.id}`;
  const questions = content.questions ?? [];
  const ids: string[][] = [
    ...(content.paragraphs ?? []).flat().map((item) => item.fact_ids),
    ...(content.sentences ?? []).map((item) => item.fact_ids),
    ...questions.flatMap((question) => question.answer_points.map((point) => point.fact_ids)),
  ];
  const numbers = citationNumbers(ids);
  const sources = [...numbers.entries()].filter(([id]) => document.facts[id] !== undefined);

  return (
    <div className="space-y-5 text-sm leading-relaxed text-slate-800">
      {content.subject && (
        <p>
          <span className="font-semibold text-slate-900">Subject: </span>
          {content.subject}
        </p>
      )}
      {content.paragraphs?.map((paragraph, index) => (
        <p key={index}>
          {paragraph.map((item, itemIndex) => (
            <Statement key={itemIndex} item={item} numbers={numbers} anchor={anchor} />
          ))}
        </p>
      ))}
      {content.sentences && content.sentences.length > 0 && (
        <p>
          {content.sentences.map((item, index) => (
            <Statement key={index} item={item} numbers={numbers} anchor={anchor} />
          ))}
        </p>
      )}
      {(["technical", "role", "behavioral"] as const).map((category) => {
        const items = questions.filter((question) => question.category === category);
        if (items.length === 0) return null;
        return (
          <Group key={category} title={CATEGORY_TEXT[category]}>
            <ol className="list-decimal space-y-3 pl-5">
              {items.map((question, index) => (
                <li key={index}>
                  <p className="font-medium text-slate-900">{question.question}</p>
                  {question.requirement && <p className="text-xs text-slate-500">From the job: {question.requirement}</p>}
                  {question.answer_points.length > 0 ? (
                    <ul className="mt-1 list-disc space-y-1 pl-5 text-slate-700">
                      {question.answer_points.map((point, pointIndex) => (
                        <li key={pointIndex}>
                          <Statement item={point} numbers={numbers} anchor={anchor} />
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-1 text-xs text-slate-500">
                      No matching experience in your profile: answer from your own memory, honestly.
                    </p>
                  )}
                </li>
              ))}
            </ol>
          </Group>
        );
      })}
      {content.gaps && content.gaps.length > 0 && (
        <Group title="Gaps to prepare for">
          <ul className="space-y-3">
            {content.gaps.map((gap, index) => (
              <li key={index} className="rounded-lg border border-amber-200 bg-amber-50/60 p-3">
                <p className="font-medium text-slate-900">{gap.question}</p>
                <p className="text-xs text-slate-500">From the job: {gap.requirement}</p>
                <p className="mt-1 text-slate-700">{gap.advice}</p>
              </li>
            ))}
          </ul>
        </Group>
      )}
      <Group title="Sources from your career profile">
        {sources.length > 0 ? (
          <ol className="space-y-1.5">
            {sources.map(([id, number]) => (
              <li key={id} id={`${anchor}-${number}`} className="flex gap-2 text-slate-700 target:rounded target:bg-blue-50">
                <span className="font-semibold text-blue-700 tabular-nums">[{number}]</span>
                <span>{document.facts[id]}</span>
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-slate-500">This draft makes no claims about your experience.</p>
        )}
      </Group>
    </div>
  );
}
