import { Button } from "@world-cup/ui/components/button";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

test("shared button forwards an accessible click", async () => {
  const user = userEvent.setup();
  const onClick = vi.fn();

  render(<Button onClick={onClick}>Run check</Button>);
  await user.click(screen.getByRole("button", { name: "Run check" }));

  expect(onClick).toHaveBeenCalledOnce();
});
