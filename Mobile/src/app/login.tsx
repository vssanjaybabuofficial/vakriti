import { router } from 'expo-router';
import { CircleHelp, Info, LogIn } from 'lucide-react-native';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { View } from 'react-native';

import { LanguageSwitcher } from '@/components/LanguageSwitcher';
import { Screen } from '@/components/Screen';
import { TextField } from '@/components/TextField';
import { AppText, Button, Notice } from '@/components/ui';
import { ApiError, isBlockedError, isNetworkError } from '@/lib/api/errors';
import { useAuth } from '@/lib/auth/AuthProvider';
import { colors, space } from '@/theme/tokens';

function toE164(local: string): string | null {
  const d = local.replace(/\D/g, '').replace(/^91(?=\d{10}$)/, '').replace(/^0/, '');
  return /^[6-9]\d{9}$/.test(d) ? `+91${d}` : null;
}

export default function LoginScreen() {
  const { t } = useTranslation();
  const { mode, signInDev, sendOtp, verifyOtp } = useAuth();
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [code, setCode] = useState('');
  const [step, setStep] = useState<'phone' | 'code'>('phone');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const explain = (e: unknown) => {
    if (isNetworkError(e)) return t('errors.network');
    if (isBlockedError(e)) return t('login.blocked');
    if (e instanceof ApiError && e.status === 429) return t('errors.tooMany');
    return t('login.failed');
  };

  const submitPhone = async () => {
    const e164 = toE164(phone);
    if (!e164) {
      setError(t('login.phoneInvalid'));
      return;
    }
    setError(null);
    setBusy(true);
    try {
      if (mode === 'dev') {
        // Stack.Protected in the root layout moves to the app once the session exists.
        await signInDev(e164, name.trim() || t('login.defaultName'));
      } else {
        await sendOtp(e164);
        setStep('code');
      }
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(false);
    }
  };

  const submitCode = async () => {
    if (code.length < 6) {
      setError(t('stepUp.enterCode'));
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await verifyOtp(code);
    } catch {
      setError(t('stepUp.wrongCode'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Screen
      edges={['top', 'bottom']}
      footer={
        step === 'phone' ? (
          <Button
            label={mode === 'dev' ? t('login.demoContinue') : t('login.sendCode')}
            icon={<LogIn color={colors.onPrimary} size={20} />}
            onPress={submitPhone}
            loading={busy}
          />
        ) : (
          <Button label={t('login.verify')} onPress={submitCode} loading={busy} />
        )
      }
    >
      <LanguageSwitcher syncToServer={false} />
      <View style={{ gap: space[1], marginTop: space[4] }}>
        <AppText variant="title" accessibilityRole="header">
          {t('login.title')}
        </AppText>
        <AppText color={colors.muted}>{t('login.subtitle')}</AppText>
      </View>

      {mode === 'dev' ? (
        <Notice tone="info" icon={<Info color={colors.infoInk} size={20} />} title={t('login.demoTitle')}>
          {t('login.demoBody')}
        </Notice>
      ) : null}

      {step === 'phone' ? (
        <View style={{ gap: space[4] }}>
          {mode === 'dev' ? (
            <TextField
              label={t('login.nameLabel')}
              hint={t('login.nameHint')}
              value={name}
              onChangeText={setName}
              autoComplete="name"
              textContentType="name"
              maxLength={80}
            />
          ) : null}
          <TextField
            label={t('login.phoneLabel')}
            hint={mode === 'dev' ? t('login.phoneHintDemo') : t('login.phoneHint')}
            prefix="+91"
            value={phone}
            onChangeText={(v) => setPhone(v.replace(/[^\d]/g, '').slice(0, 10))}
            keyboardType="phone-pad"
            autoComplete="tel"
            textContentType="telephoneNumber"
            error={error}
            maxLength={10}
          />
        </View>
      ) : (
        <View style={{ gap: space[3] }}>
          <AppText>{t('login.codeSent', { phone: `+91 ${phone}` })}</AppText>
          <TextField
            label={t('stepUp.codeLabel')}
            hint={t('login.codeHint')}
            value={code}
            onChangeText={(v) => setCode(v.replace(/\D/g, '').slice(0, 6))}
            keyboardType="number-pad"
            textContentType="oneTimeCode"
            autoComplete="sms-otp"
            error={error}
            maxLength={6}
            autoFocus
          />
          <Button kind="ghost" label={t('login.changeNumber')} onPress={() => setStep('phone')} />
        </View>
      )}

      <Notice tone="neutral" title={t('help.disclaimerTitle')}>
        {t('help.disclaimer')}
      </Notice>
      <Button
        kind="ghost"
        label={t('help.title')}
        icon={<CircleHelp color={colors.primary} size={20} />}
        onPress={() => router.push('/help')}
      />
    </Screen>
  );
}
