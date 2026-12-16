export const SPRING_SNAPPY = { type: "spring" as const, stiffness: 520, damping: 36, mass: 0.7 };
export const SPRING_SMOOTH = { type: "spring" as const, stiffness: 380, damping: 32, mass: 0.85 };
export const EASE_OUT_EXPO = [0.16, 1, 0.3, 1] as const;
export const FAST_TRANSITION = { duration: 0.16, ease: EASE_OUT_EXPO };
