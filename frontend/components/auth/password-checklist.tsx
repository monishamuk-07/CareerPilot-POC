import { Check, Circle } from "lucide-react";

import { cn } from "@/lib/cn";
import { PASSWORD_RULES } from "@/lib/validation";

/** Live checklist of the password rules enforced by the backend. */
export function PasswordChecklist({ password }: { password: string }) {
  return (
    <ul className="mt-1 grid gap-1 sm:grid-cols-3">
      {PASSWORD_RULES.map((rule) => {
        const met = rule.test(password);
        const Icon = met ? Check : Circle;
        return (
          <li
            key={rule.id}
            className={cn("flex items-center gap-1.5", met ? "text-emerald-600" : "text-slate-500")}
          >
            <Icon className="size-3.5" aria-hidden />
            <span>
              {rule.label}
              <span className="sr-only">{met ? " (met)" : " (not met)"}</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}
