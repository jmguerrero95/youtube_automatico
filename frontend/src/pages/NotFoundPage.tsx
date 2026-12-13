import { AlertTriangle } from "lucide-react";
import { Link } from "react-router-dom";

import { Card } from "@/components/ui";

export function NotFoundPage(): JSX.Element {
  return (
    <Card className="mx-auto max-w-lg p-10 text-center">
      <AlertTriangle className="mx-auto h-10 w-10 text-parchment-500" aria-hidden />
      <h1 className="mt-3 font-display text-2xl font-semibold text-ink-900">
        Página no encontrada
      </h1>
      <p className="mt-1 text-sm text-ink-500">
        La ruta solicitada no existe en Católico Video Studio.
      </p>
      <Link
        to="/"
        className="mt-5 inline-flex h-10 items-center rounded-lg bg-ink-800 px-4 text-sm font-medium text-parchment-50 hover:bg-ink-700"
      >
        Volver al panel
      </Link>
    </Card>
  );
}
