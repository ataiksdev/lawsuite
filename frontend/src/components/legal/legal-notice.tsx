/** "By continuing you agree to..." line for sign-up flows without a checkbox. */
export function LegalNotice({ action }: { action: string }) {
  return (
    <p className="text-center text-xs leading-relaxed text-slate-500 dark:text-slate-400">
      By {action}, you agree to the{' '}
      <a href="#/terms" target="_blank" rel="noopener" className="font-medium text-emerald-600 hover:underline dark:text-emerald-400">
        Terms of Service
      </a>{' '}
      and{' '}
      <a href="#/privacy" target="_blank" rel="noopener" className="font-medium text-emerald-600 hover:underline dark:text-emerald-400">
        Privacy Policy
      </a>
      .
    </p>
  );
}
