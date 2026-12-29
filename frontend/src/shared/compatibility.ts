const RED_CELL_DONORS: Record<string, string[]> = {
  "O-": ["O-"],
  "O+": ["O-", "O+"],
  "A-": ["O-", "A-"],
  "A+": ["O-", "O+", "A-", "A+"],
  "B-": ["O-", "B-"],
  "B+": ["O-", "O+", "B-", "B+"],
  "AB-": ["O-", "A-", "B-", "AB-"],
  "AB+": ["O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"],
};

const SUBSTITUTABLE = new Set(["RED_CELLS", "WHOLE_BLOOD"]);

export function allowedGroups(bloodGroup: string, component: string, substitutionEnabled: boolean): string[] {
  if (!substitutionEnabled || !SUBSTITUTABLE.has(component)) return [bloodGroup];
  return RED_CELL_DONORS[bloodGroup] || [bloodGroup];
}

export function unitCompatible(
  requestGroup: string,
  requestComponent: string,
  unitGroup: string,
  unitComponent: string,
  substitutionEnabled: boolean,
): boolean {
  if (requestComponent !== unitComponent) return false;
  return allowedGroups(requestGroup, requestComponent, substitutionEnabled).includes(unitGroup);
}
