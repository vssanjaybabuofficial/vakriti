/**
 * Design tokens mapped from Docs/DESIGN.md (px -> dp, font px -> sp).
 * Light theme only for v1.
 */
export const colors = {
  primary: '#0F5F5C',
  primaryPress: '#083B39',
  onPrimary: '#FFFFFF',
  primaryTint: '#E3EFEE',
  primaryTintStrong: '#C9E0DE',
  accent: '#E8A33D',
  accentTint: '#FBEFD9',
  ink: '#1B1F23',
  muted: '#5B6470',
  surface: '#FFFFFF',
  surface2: '#EEF1EE',
  background: '#F6F7F5',
  line: '#E3E6E1',
  lineStrong: '#8A929C',
  success: '#1E7B45',
  successTint: '#EAF5EE',
  warning: '#B26A00',
  warningInk: '#8A5200',
  warningTint: '#FBF0DC',
  danger: '#B3261E',
  dangerTint: '#F9E3E1',
  infoInk: '#1F4E79',
  infoTint: '#E6EEF6',
} as const;

export const space = { 1: 4, 2: 8, 3: 12, 4: 16, 6: 24, 8: 32, 12: 48 } as const;

export const radius = { sm: 8, md: 12, pill: 999 } as const;

/** Minimum touch target (dp). */
export const TOUCH = 48;

export const shadow1 = {
  shadowColor: '#1B1F23',
  shadowOpacity: 0.06,
  shadowRadius: 8,
  shadowOffset: { width: 0, height: 2 },
  elevation: 1,
} as const;

export type Tone = 'neutral' | 'primary' | 'success' | 'warning' | 'danger' | 'info';

export const toneColors: Record<Tone, { bg: string; fg: string; border: string }> = {
  neutral: { bg: colors.surface2, fg: colors.ink, border: colors.lineStrong },
  primary: { bg: colors.primaryTint, fg: colors.primary, border: colors.primary },
  success: { bg: colors.successTint, fg: colors.success, border: colors.success },
  warning: { bg: colors.warningTint, fg: colors.warningInk, border: colors.warning },
  danger: { bg: colors.dangerTint, fg: colors.danger, border: colors.danger },
  info: { bg: colors.infoTint, fg: colors.infoInk, border: colors.infoInk },
};
