"use client";

import { Pencil, Undo2 } from "lucide-react";
import type { ReactNode } from "react";

import { SourceBadge } from "@/components/candidate-profile/source-badge";
import { Button } from "@/components/ui/button";
import type { FieldSource } from "@/types/profile";

interface SectionCardProps {
  title: string;
  description?: string;
  source?: FieldSource;
  editing: boolean;
  onEdit: () => void;
  /** Shown when the user's version differs from what the AI extracted. */
  onUseAiVersion?: () => void;
  resetting?: boolean;
  children: ReactNode;
}

export function SectionCard({
  title,
  description,
  source,
  editing,
  onEdit,
  onUseAiVersion,
  resetting,
  children,
}: SectionCardProps) {
  return (
    <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
      <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-slate-900">{title}</h2>
            {source && <SourceBadge source={source} />}
          </div>
          {description && <p className="mt-1 text-sm text-slate-500">{description}</p>}
        </div>
        {!editing && (
          <div className="flex gap-2">
            {onUseAiVersion && (
              <Button variant="ghost" className="h-9 px-3" onClick={onUseAiVersion} loading={resetting}>
                {!resetting && <Undo2 className="size-4" aria-hidden />}
                Use AI version
              </Button>
            )}
            <Button variant="secondary" className="h-9 px-3" onClick={onEdit}>
              <Pencil className="size-4" aria-hidden />
              Edit
            </Button>
          </div>
        )}
      </header>
      {children}
    </section>
  );
}

export function FormActions({
  saving,
  onCancel,
  error,
}: {
  saving: boolean;
  onCancel: () => void;
  error: string | null;
}) {
  return (
    <div className="space-y-3 border-t border-slate-100 pt-4">
      {error && (
        <p role="alert" className="text-sm font-medium text-red-700">
          {error}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onCancel} disabled={saving}>
          Cancel
        </Button>
        <Button type="submit" loading={saving}>
          {saving ? "Saving…" : "Save"}
        </Button>
      </div>
    </div>
  );
}
