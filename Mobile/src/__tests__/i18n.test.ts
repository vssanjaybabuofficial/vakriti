import fs from 'node:fs';
import path from 'node:path';

import en from '@/lib/i18n/locales/en.json';
import hi from '@/lib/i18n/locales/hi.json';
import ta from '@/lib/i18n/locales/ta.json';

type Tree = { [k: string]: string | Tree };

function flatten(obj: Tree, prefix = ''): Record<string, string> {
  return Object.entries(obj).reduce<Record<string, string>>((acc, [k, v]) => {
    const key = prefix ? `${prefix}.${k}` : k;
    if (typeof v === 'string') acc[key] = v;
    else Object.assign(acc, flatten(v, key));
    return acc;
  }, {});
}

const flat = { en: flatten(en as Tree), ta: flatten(ta as Tree), hi: flatten(hi as Tree) };
const vars = (s: string) => [...s.matchAll(/{{\s*(\w+)\s*}}/g)].map((m) => m[1]).sort();

describe('i18n resources', () => {
  it.each(['ta', 'hi'] as const)('%s has exactly the same keys as en', (lang) => {
    const enKeys = Object.keys(flat.en).sort();
    const otherKeys = Object.keys(flat[lang]).sort();
    expect(otherKeys.filter((k) => !flat.en[k])).toEqual([]);
    expect(enKeys.filter((k) => !flat[lang][k])).toEqual([]);
  });

  it.each(['ta', 'hi'] as const)('%s keeps the same {{variables}} as en', (lang) => {
    const mismatched = Object.keys(flat.en).filter((k) => JSON.stringify(vars(flat.en[k])) !== JSON.stringify(vars(flat[lang][k] ?? '')));
    expect(mismatched).toEqual([]);
  });

  it('has no empty strings', () => {
    for (const lang of ['en', 'ta', 'hi'] as const) {
      expect(Object.entries(flat[lang]).filter(([, v]) => !v.trim())).toEqual([]);
    }
  });

  it('every literal t("key") used in src exists in en', () => {
    const root = path.join(__dirname, '..');
    const files: string[] = [];
    const walk = (dir: string) => {
      for (const f of fs.readdirSync(dir, { withFileTypes: true })) {
        const p = path.join(dir, f.name);
        if (f.isDirectory()) {
          if (f.name !== '__tests__') walk(p);
        } else if (/\.tsx?$/.test(f.name)) files.push(p);
      }
    };
    walk(root);
    const missing = new Set<string>();
    for (const file of files) {
      const src = fs.readFileSync(file, 'utf8');
      for (const m of src.matchAll(/\bt\(\s*'([a-zA-Z0-9_.]+)'/g)) {
        const key = m[1];
        const plural = `${key}_other`;
        if (!flat.en[key] && !flat.en[plural]) missing.add(`${path.relative(root, file)}: ${key}`);
      }
    }
    expect([...missing]).toEqual([]);
  });

  it('covers every case status and consent purpose', () => {
    const statuses = ['intake', 'eligibility', 'ineligible', 'documents', 'readback', 'on_hold_review', 'draft_saving', 'draft_saved', 'submitted', 'under_review', 'query_raised', 'approved', 'completed', 'rejected', 'failed'];
    for (const s of statuses) {
      expect(flat.en[`status.${s}`]).toBeTruthy();
      expect(flat.en[`application.next.${s}`]).toBeTruthy();
    }
    for (const p of ['assist', 'portal_draft', 'notify']) expect(flat.en[`consent.purposes.${p}.title`]).toBeTruthy();
  });

  it('includes the government disclaimer in all languages', () => {
    expect(flat.en['help.disclaimer']).toMatch(/not affiliated with any government/i);
    expect(flat.ta['help.disclaimer']).toBeTruthy();
    expect(flat.hi['help.disclaimer']).toBeTruthy();
  });
});
