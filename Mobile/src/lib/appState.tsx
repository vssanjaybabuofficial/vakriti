import { createContext, type ReactNode, useContext, useEffect, useState } from 'react';

import { loadSavedLanguage } from '@/lib/i18n';

interface AppStateValue {
  ready: boolean;
  languageChosen: boolean;
  markLanguageChosen: () => void;
}

const Ctx = createContext<AppStateValue>({ ready: false, languageChosen: false, markLanguageChosen: () => {} });

/** First-launch state: has the person picked a language yet? */
export function AppStateProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [languageChosen, setLanguageChosen] = useState(false);

  useEffect(() => {
    loadSavedLanguage()
      .then((l) => setLanguageChosen(!!l))
      .catch(() => {})
      .finally(() => setReady(true));
  }, []);

  return (
    <Ctx.Provider value={{ ready, languageChosen, markLanguageChosen: () => setLanguageChosen(true) }}>{children}</Ctx.Provider>
  );
}

export function useAppState() {
  return useContext(Ctx);
}
