import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { ProjectDetail, Scene } from "@/api/types";
import { ContactSheetReview } from "@/components/ContactSheetReview";

const scenes: Scene[] = [
  {
    id: 1,
    project_id: "project-123",
    index: 1,
    kind: "normal",
    status: "image_ready",
    text: "En el principio, Dios creó los cielos y la tierra.",
    prompt: "An ancient shepherd under a starry sky, black ink",
    chapter_title: "El silencio de la promesa",
    quote_text: null,
    quote_reference: null,
    is_short: false,
    duration_seconds: 62.5,
    duration_label: "01:02",
    has_audio: true,
    has_image: true,
    image_url: "/api/scenes/1/image?v=1",
    audio_url: "/api/scenes/1/audio?v=1",
    error_message: null,
    updated_at: "2026-12-13T10:00:00Z",
  },
  {
    id: 2,
    project_id: "project-123",
    index: 2,
    kind: "normal",
    status: "image_ready",
    text: "Una estrella guió a los sabios hacia el niño.",
    prompt: "A bright star over Bethlehem, black ink",
    chapter_title: "La promesa",
    quote_text: null,
    quote_reference: null,
    is_short: true,
    duration_seconds: 48,
    duration_label: "00:48",
    has_audio: true,
    has_image: true,
    image_url: "/api/scenes/2/image?v=2",
    audio_url: null,
    error_message: null,
    updated_at: "2026-12-13T10:05:00Z",
  },
  {
    id: 3,
    project_id: "project-123",
    index: 3,
    kind: "normal",
    status: "pending",
    text: "La promesa continúa hoy.",
    prompt: "A candle in the dark, black ink",
    chapter_title: null,
    quote_text: null,
    quote_reference: null,
    is_short: false,
    duration_seconds: null,
    duration_label: "00:00",
    has_audio: false,
    has_image: false,
    image_url: null,
    audio_url: null,
    error_message: null,
    updated_at: null,
  },
];

const project: ProjectDetail = {
  id: "project-123",
  title: "La promesa que atraviesa los siglos",
  status: "awaiting_review",
  progress: 45,
  current_stage: "Revisión visual",
  duration_seconds: null,
  estimated_duration_seconds: 680,
  duration_label: "11:20",
  scene_count: 3,
  short_scene_count: 1,
  error_message: null,
  created_at: "2026-12-13T09:00:00Z",
  updated_at: "2026-12-13T10:10:00Z",
  queue_position: null,
  has_video: false,
  has_short: false,
  is_paused: false,
  script_text: "TEXTO: ...",
  voice: "es-CO-GonzaloNeural",
  voice_rate: "-4%",
  visual_style: "ink",
  persona: "",
  pause_for_review: true,
  review_approved: false,
  generate_short: true,
  music_asset_id: null,
  parchment_asset_id: null,
  seal_asset_id: null,
  chapters: [],
  has_subtitles: false,
  has_timestamps: false,
  has_contact_sheet: true,
  scenes,
  deliverables: [],
};

describe("ContactSheetReview", () => {
  it("muestra la hoja de contacto y el resumen del lote", () => {
    render(
      <ContactSheetReview
        project={project}
        onRegenerate={vi.fn()}
        onSaveScene={vi.fn()}
        onApprove={vi.fn()}
      />,
    );

    const sheet = screen.getByAltText(/hoja de contacto/i);
    expect(sheet).toHaveAttribute("src", expect.stringContaining("/api/projects/project-123/file/contact_sheet"));
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText("2/3")).toBeInTheDocument();
    expect(screen.getByText("11:20")).toBeInTheDocument();
    expect(screen.getByText(/Quedan 1 escenas sin imagen/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Aprobar y renderizar/ })).toBeDisabled();
  });

  it("permite regenerar una escena con el prompt editado", async () => {
    const user = userEvent.setup();
    const onRegenerate = vi.fn().mockResolvedValue(undefined);
    render(
      <ContactSheetReview
        project={{ ...project, scenes: scenes.map((scene) => ({ ...scene, has_image: true })) }}
        onRegenerate={onRegenerate}
        onSaveScene={vi.fn()}
        onApprove={vi.fn()}
      />,
    );

    const prompt = screen.getByLabelText("Prompt de la escena 1");
    await user.clear(prompt);
    await user.type(prompt, "A new sacred prompt");
    await user.click(screen.getByRole("button", { name: "Regenerar escena 1" }));

    await waitFor(() => {
      expect(onRegenerate).toHaveBeenCalledWith(1, "A new sacred prompt");
    });
  });

  it("guarda los cambios de narración de una escena", async () => {
    const user = userEvent.setup();
    const onSaveScene = vi.fn().mockResolvedValue(undefined);
    render(
      <ContactSheetReview
        project={project}
        onRegenerate={vi.fn()}
        onSaveScene={onSaveScene}
        onApprove={vi.fn()}
      />,
    );

    const narration = screen.getByLabelText("Narración de la escena 1");
    await user.clear(narration);
    await user.type(narration, "Narración corregida.");
    await user.click(screen.getByRole("button", { name: "Guardar" }));

    await waitFor(() => {
      expect(onSaveScene).toHaveBeenCalledWith(1, {
        prompt: scenes[0].prompt,
        text: "Narración corregida.",
      });
    });
  });

  it("aprueba la revisión cuando todas las imágenes están listas", async () => {
    const user = userEvent.setup();
    const onApprove = vi.fn().mockResolvedValue(undefined);
    render(
      <ContactSheetReview
        project={{ ...project, scenes: scenes.map((scene) => ({ ...scene, has_image: true })) }}
        onRegenerate={vi.fn()}
        onSaveScene={vi.fn()}
        onApprove={onApprove}
      />,
    );

    const approve = screen.getByRole("button", { name: /Aprobar y renderizar/ });
    expect(approve).toBeEnabled();
    await user.click(approve);
    await waitFor(() => expect(onApprove).toHaveBeenCalledTimes(1));
  });
});
