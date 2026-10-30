import type { Frequency } from "@finura/shared-types";

import { Button } from "@/components/ui/button";

const FREQUENCIES: { value: Frequency; label: string }[] = [
  { value: "annual", label: "Annual" },
  { value: "quarterly", label: "Quarterly" },
];

export function FrequencyToggle({ value, onChange }: { value: Frequency; onChange: (value: Frequency) => void }) {
  return (
    <div role="group" aria-label="Periods" className="inline-flex gap-1 rounded-lg bg-muted p-1">
      {FREQUENCIES.map((f) => (
        <Button
          key={f.value}
          size="sm"
          variant={value === f.value ? "outline" : "ghost"}
          aria-pressed={value === f.value}
          onClick={() => onChange(f.value)}
        >
          {f.label}
        </Button>
      ))}
    </div>
  );
}
