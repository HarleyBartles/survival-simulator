"""Compatibility exports for the People-owned staff roster validator."""

from world.people.roster_validation import (
    CookWindowGap as CookWindowGap,
    FamilyCoverageGap as FamilyCoverageGap,
    RosterAnalysis as RosterAnalysis,
    StaffRosterEntry as StaffRosterEntry,
    StaffRosterValidationRequest as StaffRosterValidationRequest,
    StructuralError as StructuralError,
    _available as _available,
    _coverage_gaps as _coverage_gaps,
    _member_value as _member_value,
    _on_shift as _on_shift,
    _staff_roster_analysis_payload as _staff_roster_analysis_payload,
    _structural_errors as _structural_errors,
    analyze_staff_roster as analyze_staff_roster,
)
