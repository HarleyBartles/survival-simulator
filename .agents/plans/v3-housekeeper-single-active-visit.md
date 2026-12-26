# V3 Housekeeper Single Active Visit Fix

**Goal:** Keep a housekeeper from accepting or being offered a second room obligation while an earlier room visit is still active.

**Architecture:** The housekeeping domain owns the active visit predicate. Manager offer generation, direct housekeeper choice generation, and accepted-offer revalidation all use that predicate. A stale offer response records `unavailable` and leaves its obligation available.

**Acceptance:** In a supported first-hotel Run, accept one cleaning offer, then answer a second already-delivered offer to the same housekeeper. The second response is unavailable, the second obligation remains unclaimed, and only one active visit exists. New manager choices do not offer additional room-cleaning work to the busy housekeeper.

**Recovery:** A rejected stale response remains causally linked to its offer and does not partially claim the obligation or create a visit. Worker recovery continues to reconstruct the single persisted active visit through existing housekeeping timers.

**Stop conditions:** Stop if enforcing the existing one-visit rule requires queueing multiple rooms, changing room access/consent, or altering housekeeping duration or rollover behavior.

**Verification:** The repository MySQL-backed stale-offer test failed on the original implementation because both offers were accepted. After the fix it proves one active visit, one claimed obligation, and no remaining housekeeping opportunity for the busy housekeeper. Relevant manager offer and housekeeping choice tests remain in the focused verification set.
