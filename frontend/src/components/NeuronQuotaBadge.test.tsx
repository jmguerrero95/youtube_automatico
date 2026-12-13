import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Usage } from "@/api/types";
import { NeuronQuotaBadge } from "@/components/NeuronQuotaBadge";

const usage: Usage = {
  usage_date: "2026-12-13",
  images_generated: 12,
  neurons_used: 696,
  neuron_limit: 10000,
  neurons_remaining: 9304,
  images_remaining: 160,
  percent_used: 6.96,
  resets_at_utc: "2026-12-14T00:00:00Z",
  neurons_per_image: 58,
};

describe("NeuronQuotaBadge", () => {
  it("muestra las imágenes restantes y el consumo de neuronas", () => {
    render(<NeuronQuotaBadge usage={usage} />);

    expect(screen.getByText(/imágenes restantes/i)).toBeInTheDocument();
    expect(screen.getByText("160")).toBeInTheDocument();
    expect(screen.getByText(/696 \/ 10\.000 neuronas/i)).toBeInTheDocument();
    expect(screen.getByText(/se reinicia el/i)).toBeInTheDocument();
    expect(screen.getByText("Operativa")).toBeInTheDocument();
  });

  it("advierte cuando la cuota está baja", () => {
    render(
      <NeuronQuotaBadge
        usage={{ ...usage, neurons_used: 9400, percent_used: 94, images_remaining: 10 }}
      />,
    );

    expect(screen.getByText("Cuota baja")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "94");
  });

  it("ofrece un estado neutro sin datos de cuota", () => {
    render(<NeuronQuotaBadge usage={null} />);
    expect(screen.getByText(/cuota flux sin datos/i)).toBeInTheDocument();
  });

  it("presenta una variante compacta para la cabecera", () => {
    render(<NeuronQuotaBadge usage={usage} compact />);
    expect(screen.getByText("160 imágenes")).toBeInTheDocument();
    expect(screen.getByText(/cuota flux/i)).toBeInTheDocument();
  });
});
