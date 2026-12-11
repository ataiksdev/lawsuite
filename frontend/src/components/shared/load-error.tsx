import { AlertTriangle } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';

interface LoadErrorProps {
  title?: string;
  message: string;
  onRetry?: () => void;
}

/** Shown when a page's data failed to load, so a failure never looks like "no data yet". */
export function LoadError({ title = "Couldn't load this page", message, onRetry }: LoadErrorProps) {
  return (
    <Card className="border-dashed border-red-200 dark:border-red-900/50">
      <CardContent className="flex flex-col items-center gap-3 py-16 text-center">
        <AlertTriangle className="h-8 w-8 text-red-400" />
        <p className="text-sm font-medium text-slate-700 dark:text-slate-300">{title}</p>
        <p className="max-w-sm text-sm text-slate-500">{message}</p>
        {onRetry && (
          <Button variant="outline" size="sm" onClick={onRetry}>
            Try again
          </Button>
        )}
      </CardContent>
    </Card>
  );
}
