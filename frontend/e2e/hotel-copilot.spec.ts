import { expect, test } from "@playwright/test";

const DEMO_PASSWORD = process.env.E2E_DEMO_PASSWORD ?? "HotelDemo2026!";

test.describe("Hotel Copilot End-to-End Flow", () => {
  test("Front Desk room move 203 -> 305, Back Office TO contract PDF check, and Manager Audit Log", async ({
    page,
  }) => {
    // 1. Login as Front Desk (Grand Hotel Aurora)
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Hotel Copilot" })).toBeVisible();

    await page.getByLabel("Email aziendale").fill("desk@aurora.it");
    await page.getByLabel("Password").fill(DEMO_PASSWORD);
    await page.getByRole("button", { name: "Accedi" }).click();

    await expect(page.getByRole("heading", { name: "Grand Hotel Aurora" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Front Desk Giornaliero" })).toBeVisible();
    // RBAC check: Front Desk does NOT see Management Insights
    await expect(page.getByRole("button", { name: "Management Insights" })).toHaveCount(0);

    // 2. Open Desk Copilot and ask to move Mario Rossi from 203 -> 305
    await page.getByRole("button", { name: "Desk Copilot" }).click();
    await expect(page.getByRole("button", { name: "Contratti B2B" })).toHaveCount(0);
    const chatInput = page.getByLabel("Chiedi a Desk Copilot");
    await chatInput.fill("Sposta Mario Rossi dalla 203 in una camera pulita stessa categoria");
    await page.getByRole("button", { name: "Invia" }).click();

    // Wait for citation badge + 1-click Action Card
    await expect(
      page.getByRole("button", { name: /\[SOP_FrontDesk_Aurora\.pdf · p\. \d+\]/ }).first(),
    ).toBeVisible();
    // The card summary is also echoed in the reply text: target the card's own paragraph.
    await expect(page.getByText(/^Sposta Mario Rossi da 203 → 305/)).toBeVisible();

    // Verify right-side local PDF viewer loaded SOP_FrontDesk_Aurora.pdf
    const pdfPane = page.getByLabel("Viewer PDF documento citato");
    await expect(pdfPane).toContainText("SOP_FrontDesk_Aurora.pdf");
    await expect(pdfPane.locator("canvas")).toBeVisible();

    // 3. Click 1-click Confirm on the Action Card (Human-in-the-Loop)
    await page.getByRole("button", { name: "Conferma" }).click();
    await expect(page.getByText("Eseguita", { exact: true })).toBeVisible();

    // 4. Verify live Mini-PMS Quadro Camere reflects 203 -> 305 + Housekeeping ticket
    await page.getByRole("button", { name: "Quadro Camere" }).click();
    await expect(page.getByRole("heading", { name: "Quadro Camere Live" })).toBeVisible();
    await expect(page.getByText("Mario Rossi", { exact: true })).toBeVisible();
    await expect(
      page.getByText(/Riassetto camera 203 dopo spostamento ospite Mario Rossi -> 305/),
    ).toBeVisible();

    // 5. Logout Front Desk -> Login as Back Office
    await page.getByRole("button", { name: "Esci" }).click();
    await expect(page.getByRole("button", { name: "Accedi" })).toBeVisible();

    await page.getByLabel("Email aziendale").fill("backoffice@aurora.it");
    await page.getByLabel("Password").fill(DEMO_PASSWORD);
    await page.getByRole("button", { name: "Accedi" }).click();

    const propertySelector = page.getByLabel("Seleziona struttura");
    await expect(propertySelector).toBeVisible();
    await propertySelector.selectOption({ label: "Grand Hotel Aurora (Back Office)" });
    await expect(page.getByRole("heading", { name: "Grand Hotel Aurora" })).toBeVisible();

    // 6. Verify Back Office can query active TO contract Alpitour 2026 & open PDF viewer
    await page.getByRole("button", { name: "Desk Copilot" }).click();
    await page.getByRole("button", { name: "Contratti B2B" }).click();
    await page
      .getByLabel("Chiedi a Desk Copilot")
      .fill("Quali sono le penali cancellazione Alpitour?");
    await page.getByRole("button", { name: "Invia" }).click();

    await expect(page.getByText(/50% tra 13 e 7 giorni/)).toBeVisible();
    const contractCitation = page
      .getByRole("button", { name: /\[Contratto_Alpitour_2026\.pdf · p\. \d+\]/ })
      .first();
    await expect(contractCitation).toBeVisible();
    await contractCitation.click();

    // Expired 2024 contract must NOT appear by default
    await expect(page.getByText("Contratto_Alpitour_2024_Scaduto.pdf")).toHaveCount(0);
    await expect(page.getByLabel("Viewer PDF documento citato")).toContainText(
      "Contratto_Alpitour_2026.pdf",
    );

    // 7. Logout Back Office -> Login as Manager & verify Audit Log recorded the room move
    await page.getByRole("button", { name: "Esci" }).click();
    await page.getByLabel("Email aziendale").fill("manager@aurora.it");
    await page.getByLabel("Password").fill(DEMO_PASSWORD);
    await page.getByRole("button", { name: "Accedi" }).click();

    await page.getByRole("button", { name: "Management Insights" }).click();
    await expect(
      page.getByText(/Dati esclusivamente aggregati per struttura, turno e reparto/),
    ).toBeVisible();
    await expect(page.getByText("action.move_guest_room.confirmed")).toBeVisible();
  });
});
