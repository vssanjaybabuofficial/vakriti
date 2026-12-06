import { ShieldCheck, X } from 'lucide-react-native';
import { type ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Modal, Pressable, StyleSheet, View } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { TextField } from '@/components/TextField';
import { AppText, Button } from '@/components/ui';
import { setAuthHooks } from '@/lib/api/client';
import { api } from '@/lib/api/endpoints';
import { ApiError } from '@/lib/api/errors';
import { useFirebaseAuth } from '@/lib/config';
import { colors, radius, space, TOUCH } from '@/theme/tokens';

import { useAuth } from './AuthProvider';
import * as fb from './firebase';

/**
 * Step-up OTP sheet (plan M18). Any API call that answers "step-up required" opens this
 * sheet; when the backend accepts the code the original call is retried automatically.
 * Dev mode: the backend accepts 123456. Firebase mode: we re-verify the phone number with a
 * fresh SMS code and send the new Firebase ID token as `otp_token`.
 */
export function StepUpProvider({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const { me } = useAuth();
  const reduced = useReducedMotion();
  const insets = useSafeAreaInsets();
  const [open, setOpen] = useState(false);
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [smsSent, setSmsSent] = useState(false);
  const resolver = useRef<((ok: boolean) => void) | null>(null);
  const pending = useRef<Promise<boolean> | null>(null);
  const confirmation = useRef<Awaited<ReturnType<typeof fb.startPhoneSignIn>> | null>(null);

  const finish = useCallback((ok: boolean) => {
    resolver.current?.(ok);
    resolver.current = null;
    pending.current = null;
    setOpen(false);
    setCode('');
    setError(null);
    setSmsSent(false);
    confirmation.current = null;
  }, []);

  const sendSms = useCallback(async () => {
    if (!useFirebaseAuth) return;
    const phone = me?.phone ?? (await fb.currentPhone());
    if (!phone) {
      setError(t('stepUp.noPhone'));
      return;
    }
    try {
      setBusy(true);
      confirmation.current = await fb.startPhoneSignIn(phone);
      setSmsSent(true);
    } catch {
      setError(t('stepUp.smsFailed'));
    } finally {
      setBusy(false);
    }
  }, [me?.phone, t]);

  const sendSmsRef = useRef(sendSms);
  useEffect(() => {
    sendSmsRef.current = sendSms;
  }, [sendSms]);

  useEffect(() => {
    setAuthHooks({
      requestStepUp: () => {
        if (pending.current) return pending.current;
        pending.current = new Promise<boolean>((resolve) => {
          resolver.current = resolve;
          setOpen(true);
          // Firebase mode: send the re-verification SMS as the sheet opens.
          if (useFirebaseAuth) sendSmsRef.current();
        });
        return pending.current;
      },
    });
  }, []);

  const verify = async () => {
    if (code.trim().length < 4) {
      setError(t('stepUp.enterCode'));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      let otpToken = code.trim();
      if (useFirebaseAuth) {
        if (!confirmation.current) throw new Error('no_sms');
        otpToken = await fb.confirmCode(confirmation.current, code.trim());
      }
      await api.stepUp(otpToken);
      finish(true);
    } catch (e) {
      setError(e instanceof ApiError && e.status === 429 ? t('errors.tooMany') : t('stepUp.wrongCode'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {children}
      <Modal
        visible={open}
        transparent
        animationType={reduced ? 'fade' : 'slide'}
        onRequestClose={() => finish(false)}
        statusBarTranslucent
      >
        <View style={s.backdrop}>
          <View style={[s.sheet, { paddingBottom: space[4] + insets.bottom }]} accessibilityViewIsModal>
            <View style={s.header}>
              <ShieldCheck color={colors.primary} size={24} accessibilityElementsHidden />
              <AppText variant="panelTitle" accessibilityRole="header" style={{ flex: 1 }}>
                {t('stepUp.title')}
              </AppText>
              <Pressable
                onPress={() => finish(false)}
                accessibilityRole="button"
                accessibilityLabel={t('common.close')}
                style={s.close}
                hitSlop={8}
              >
                <X color={colors.ink} size={24} />
              </Pressable>
            </View>
            <AppText>{t('stepUp.body')}</AppText>
            <TextField
              label={t('stepUp.codeLabel')}
              hint={useFirebaseAuth ? (smsSent ? t('stepUp.smsSent') : t('stepUp.sendingSms')) : t('stepUp.devHint')}
              error={error}
              value={code}
              onChangeText={(v) => setCode(v.replace(/\D/g, '').slice(0, 6))}
              keyboardType="number-pad"
              textContentType="oneTimeCode"
              autoComplete="sms-otp"
              autoFocus
              maxLength={6}
            />
            <Button label={t('stepUp.verify')} onPress={verify} loading={busy} />
            {useFirebaseAuth ? (
              <Button kind="ghost" label={t('stepUp.resend')} onPress={sendSms} disabled={busy} />
            ) : null}
          </View>
        </View>
      </Modal>
    </>
  );
}

const s = StyleSheet.create({
  backdrop: { flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(27,31,35,0.4)' },
  sheet: {
    backgroundColor: colors.surface,
    borderTopLeftRadius: radius.md,
    borderTopRightRadius: radius.md,
    padding: space[4],
    gap: space[4],
  },
  header: { flexDirection: 'row', alignItems: 'center', gap: space[2] },
  close: { minWidth: TOUCH, minHeight: TOUCH, alignItems: 'center', justifyContent: 'center' },
});
