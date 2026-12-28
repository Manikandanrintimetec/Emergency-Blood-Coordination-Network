export const AWAITING_CLINICAL_RELEASE = "Awaiting clinical release";

export type ClinicalReleaseResult = {
  status: string;
  same_person_reasons: string[];
};

const REASONS: Record<string, string> = {
  created_request: "created this request",
  reserved_unit: "reserved one of its units",
  cleared_unit: "cleared one of its units",
};

export function releaseMessage(result: ClinicalReleaseResult): string {
  const done = `Clinical release approved. Status: ${result.status}.`;
  if (result.same_person_reasons.length === 0) return done;
  const steps = result.same_person_reasons.map((reason) => REASONS[reason] || reason).join(", ");
  return `${done} Audit warning: you also ${steps}.`;
}
