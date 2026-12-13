import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Validation } from "@/api/types";
import { ScriptEditor } from "@/components/ScriptEditor";

const validation: Validation = {
  words: 1642,
  characters: 9876,
  scenes: 4,
  normal_scenes: 3,
  quote_scenes: 1,
  short_scenes: 1,
  estimated_duration_seconds: 680,
  estimated_duration_label: "11:20",
  estimated_neurons: 174,
  warnings: ["El bloque [SHORT] supera 60 segundos; YouTube Shorts admite hasta 60s."],
  errors: [],
  chapters: [
    { title: "El silencio de la promesa", scene_index: 1, seconds: 0, timestamp: "00:00" },
    { title: "El desierto que enseña a esperar", scene_index: 2, seconds: 0, timestamp: "00:00" },
  ],
  short_estimated_seconds: 42,
};

describe("ScriptEditor", () => {
  it("muestra métricas, advertencias y capítulos detectados", () => {
    render(
      <ScriptEditor
        value={"TEXTO: En el principio..."}
        onChange={vi.fn()}
        validation={validation}
      />,
    );

    expect(screen.getByText("1642")).toBeInTheDocument();
    expect(screen.getByText("4")).toBeInTheDocument();
    expect(screen.getByText("11:20")).toBeInTheDocument();
    expect(screen.getByText("174")).toBeInTheDocument();
    expect(screen.getByText(/Objetivo largo cumplido/)).toBeInTheDocument();
    expect(screen.getByText(/supera 60 segundos/)).toBeInTheDocument();
    expect(screen.getByText(/El silencio de la promesa/)).toBeInTheDocument();
    expect(screen.getByText(/El desierto que enseña a esperar/)).toBeInTheDocument();
  });

  it("inserta etiquetas en el cursor y notifica el cambio", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <ScriptEditor value={"Primera línea"} onChange={onChange} validation={validation} />,
    );

    await user.click(screen.getByRole("button", { name: "Capítulo" }));
    expect(onChange).toHaveBeenCalledTimes(1);
    const inserted = onChange.mock.calls[0][0] as string;
    expect(inserted).toContain("[CAPITULO: Nuevo capítulo]");
    expect(inserted).toContain("Primera línea");
  });

  it("carga la plantilla completa de cuatro escenas", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<ScriptEditor value="" onChange={onChange} validation={null} />);

    await user.click(screen.getByRole("button", { name: "Usar plantilla" }));
    const template = onChange.mock.calls[0][0] as string;
    expect(template).toContain("[CAPITULO: Introducción]");
    expect(template).toContain("[CITA:");
    expect(template).toContain("[SHORT]");
    expect(template).toContain("PROMPT:");
  });

  it("muestra errores de validación y permite editar el guion", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <ScriptEditor
        value=""
        onChange={onChange}
        validation={{ ...validation, errors: ["El guion está vacío."], warnings: [] }}
      />,
    );

    expect(screen.getByText("El guion está vacío.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Texto del guion"), "Nuevo texto");
    expect(onChange).toHaveBeenCalled();
  });
});
