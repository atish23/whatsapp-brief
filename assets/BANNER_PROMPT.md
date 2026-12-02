# Banner image prompt

Generate with Gemini (or any image model), save it as `assets/banner.png` (1600×640), and uncomment the `<img>` line at
the top of `README.md`.

## Prompt

```
A clean, premium GitHub repository banner, 1600x640, dark mode. Left half: the bold title "WhatsApp Brief" in a modern
geometric sans-serif (like Inter or SF Pro), pure white, with a one-line subtitle beneath in soft gray: "Read 500
messages in 30 seconds." Right half: a stylized, minimal illustration of a stack of chat bubbles (WhatsApp green
#25D366 and dark teal #128C7E) flowing left-to-right through a thin glowing funnel and condensing into a single neat
card. The card shows three short lines with tiny icons: a check mark, a link icon, and a laughing emoji. Subtle
depth, soft green glow, fine grid texture in the background, generous negative space, flat vector style with gentle
gradients, no 3D clutter. No real WhatsApp logo, no phone mockups, no people, no extra text besides the title and
subtitle. Crisp, centered composition, high contrast, looks like a top open-source project's hero image.
```

## Social preview variant (1280×640, for GitHub Settings → Social preview)

```
Same style as above, 1280x640, title "WhatsApp Brief" centered, subtitle "Your WhatsApp, as a daily brief — for
Claude Code, Antigravity & any AI agent", chat-bubbles-into-card illustration below the text, dark background,
WhatsApp green accents, no logos, no extra text.
```

Tips: if the model misspells the title, generate the art without text ("no text") and add the title yourself in Figma or
Canva. Keep the file under ~500 KB (export as PNG or high-quality JPG).
