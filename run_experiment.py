"""
Experiment script for eye tracking experiment.

Presents images one by one (5 s) with fixation crosses in between
(3 s, left or right). Participant ID first, then instructions.
Logs trial order, image type, on-screen image position, and the
on-screen pixel position of the hidden marker (from targets.csv).
Also saves the recorded gaze samples together with the trial they
belong to.
"""
import random, time
import tkinter as tk
from pathlib import Path
import pandas as pd
import hengam
from PIL import Image, ImageTk

root = tk.Tk()
root.attributes("-fullscreen", True)
root.update_idletasks()
SCREEN_WIDTH = root.winfo_screenwidth()
SCREEN_HEIGHT = root.winfo_screenheight()

IMG_MS = 5000             # image duration
FIX_MS = 3000             # fixation duration
BG_COLOR = "#808080"
FIX_COLOR = "#4d4d4d"

OUTPUT_FILE_TEMPLATE = "experiment_log_{participant}.csv"
GAZE_FILE_TEMPLATE = "gaze_data_{participant}.csv"
STIM_FOLDERS = {"color": "color", "gray": "gray"}
TARGETS_FILE = "targets.csv"
TARGETS = pd.read_csv(TARGETS_FILE).set_index("Theme")

OUTPUT_DIR = Path("results")
OUTPUT_DIR.mkdir(exist_ok=True)

tracker = None
all_samples = []
session = None

def show_text(canvas, lines, size=18, spacing=60):
    """Display instruction text centrally."""
    y = SCREEN_HEIGHT / 2 - (len(lines) - 1) * spacing / 2
    for line in lines:
        canvas.create_text(SCREEN_WIDTH / 2, y, text=line, fill="white", font=("Helvetica", size))
        y += spacing

def ask_participant(canvas):
    """Ask for the participant number, return it via Enter."""
    show_text(canvas, ["Participant number:"], size=24, spacing=0)
    entry = tk.Entry(font=("Helvetica", 20), justify="center")
    entry.focus_set()
    canvas.create_window(SCREEN_WIDTH / 2, SCREEN_HEIGHT / 2 + 60, window=entry)

    def on_enter(event):
        participant = entry.get().strip()
        if not participant:
            return
        entry.destroy()
        show_instructions(canvas, participant)
    entry.bind("<Return>", on_enter)

def show_instructions(canvas, participant):
    """Explain the task, start the experiment on SPACE."""
    canvas.delete("all")
    show_text(canvas, [
        "Welcome!",
        "You will see a series of images. Each image appears for a brief period of time.",
        "Look for the marker hidden in every image.",
        "Between images, a fixation cross will appear on the left or right side.",
        "Please fixate the cross when shown.",
        "",
        "Press SPACE to begin.",
    ], size=20)
    root.bind("<space>", lambda e: run_trials(canvas, participant))

def has_category_run(seq):
    """True if two consecutive trials share the same category prefix."""
    cats = [p.stem.rsplit(" ", 1)[0] for p, _ in seq]
    return any(a == b for a, b in zip(cats, cats[1:]))

def make_order():
    """Each image once, shuffled, randomly assigned to color or grayscale,
    with no two consecutive images from the same category."""
    themes = sorted({p.stem for p in Path("color").glob("*.png")})
    random.shuffle(themes)
    n_color = len(themes) // 2
    order = []
    for k, theme in enumerate(themes):
        condition = "color" if k < n_color else "gray"
        order.append((Path(STIM_FOLDERS[condition]) / f"{theme}.png", condition))
    random.shuffle(order)
    while has_category_run(order):
        random.shuffle(order)
    return order

def run_trials(canvas, participant):
    """Alternate fixation and image screens until all images are shown."""
    global all_samples, session

    root.unbind("<space>")

    all_samples = []
    session = {
        "i": 0,
        "participant": participant,
        "order": make_order(),
        "log": [],
        "current_image": None,
        "current_condition": None,
        "finished": False,
    }
    show_fixation(canvas, lambda: show_image(canvas, session))

def show_fixation(canvas, next_fn):
    """Draw a fixation cross on one side of the screen."""
    canvas.delete("all")
    side = random.choice(("left", "right"))
    cx = SCREEN_WIDTH * (0.25 if side == "left" else 0.75)
    cy = SCREEN_HEIGHT / 2
    canvas.create_line(cx - 20, cy, cx + 20, cy, fill=FIX_COLOR, width=3)
    canvas.create_line(cx, cy - 20, cx, cy + 20, fill=FIX_COLOR, width=3)
    root.after(FIX_MS, next_fn)

def save_log(state):
    """Rewrite the trial log to CSV after every trial."""
    output_file = OUTPUT_DIR / OUTPUT_FILE_TEMPLATE.format(participant=state["participant"])

    pd.DataFrame(state["log"]).to_csv(output_file, index=False)

    print(f"Trial log saved to: {output_file}")

def show_image(canvas, state):
    """Show one centered image for IMG_MS, then ask which marker was seen."""
    global photo
    canvas.delete("all")
    if state["i"] >= len(state["order"]):
        finish_session(state)
        show_done(canvas)
        return
    path, condition = state["order"][state["i"]]
    theme = path.stem
    photo = ImageTk.PhotoImage(Image.open(path).convert("RGB"))
    item = canvas.create_image(SCREEN_WIDTH / 2, SCREEN_HEIGHT / 2, anchor="center", image=photo)
    x, y = canvas.coords(item)
    w, h = photo.width(), photo.height()
    img_x, img_y = x - w / 2, y - h / 2
    row = TARGETS.loc[theme]
    entry = {"order": state["i"] + 1, "theme": theme, "version": condition,
             "img_x_px": img_x, "img_y_px": img_y,
             "disp_w": w, "disp_h": h,
             "marker_x_img": row["x"], "marker_y_img": row["y"],
             "marker_cx_img": row["cx"], "marker_cy_img": row["cy"],
             "marker_letter": row["letter"], "marker_rot": row["rot"],
             "marker_x_scr": img_x + row["x"], "marker_y_scr": img_y + row["y"],
             "marker_cx_scr": img_x + row["cx"], "marker_cy_scr": img_y + row["cy"]}
    state["log"].append(entry)
    state["i"] += 1
    save_log(state)

    # Start gaze recording when image appears
    state["current_image"] = theme
    state["current_condition"] = condition
    tracker.clear()
    tracker.start_recording()

    root.after(IMG_MS, lambda: finish_image(canvas, state, entry))

def finish_image(canvas, state, entry):
    """Stop recording, collect gaze samples, then ask which marker was seen."""
    tracker.stop_recording()
    collect_samples(state)
    state["current_image"] = None
    state["current_condition"] = None

    ask_marker(canvas, state, entry)

def collect_samples(state):
    """Add the samples of the last image to the session, labelled with the trial."""
    global all_samples

    samples = pd.DataFrame(tracker.get_samples())
    samples["image"] = state["current_image"]
    samples["order"] = state["i"]           # state["i"] was incremented when the image appeared
    samples["participant"] = state["participant"]
    samples["condition"] = state["current_condition"]
    all_samples.append(samples)

def save_gaze_data(state):
    """Save all gaze samples to a CSV named by participant."""
    global all_samples

    if not all_samples:
        print("No gaze samples recorded; gaze CSV not written.")
        return

    df = pd.concat(all_samples, ignore_index=True)
    output_file = OUTPUT_DIR / GAZE_FILE_TEMPLATE.format(participant=state["participant"])
    df.to_csv(output_file, index=False)

    print(f"Gaze data saved to: {output_file} ({len(df)} samples)")

def finish_session(state):
    """Save the trial log and the gaze data once per session."""
    if state["finished"]:
        return
    state["finished"] = True
    save_log(state)
    save_gaze_data(state)

def ask_marker(canvas, state, entry):
    """Ask which marker the participant saw; answer via keys or click."""
    canvas.delete("all")
    canvas.configure(cursor="")
    show_text(canvas, ["Which marker did you see?"], size=24, spacing=0)
    t0 = time.perf_counter()

    buttons = {}
    for label, fx, sym in (("T", 0.35, "←"), ("Did not find", 0.5, "↑"), ("L", 0.65, "→")):
        cx = SCREEN_WIDTH * fx
        cy = SCREEN_HEIGHT * 0.68
        bw, bh = 180, 110
        rect = canvas.create_rectangle(cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2,
                                       fill="#a0a0a0", outline="#d0d0d0", width=2)
        lab = canvas.create_text(cx, cy - bh / 2 + 22, text=label,
                                 fill="white", font=("Helvetica", 16))
        arw = canvas.create_text(cx, cy + 22, text=sym, fill="white", font=("Helvetica", 28))
        buttons[label] = (rect, lab, arw)

    def flash(label):
        canvas.itemconfigure(buttons[label][0], fill="#ffffff")

    def record(choice):
        for key in ("<KeyPress-Left>", "<KeyPress-Up>", "<KeyPress-Right>"):
            root.unbind(key)
        entry["response"] = choice
        entry["correct"] = choice == entry["marker_letter"]
        entry["rt_ms"] = (time.perf_counter() - t0) * 1000
        save_log(state)
        show_fixation(canvas, lambda: show_image(canvas, state))

    bindings = {"<KeyPress-Left>": "T", "<KeyPress-Up>": "Did not find", "<KeyPress-Right>": "L"}
    for key, choice in bindings.items():
        root.bind(key, lambda e, c=choice: (flash(c), record(c)))

def quit_experiment(event=None):
    """Escape: keep what was recorded so far, then close."""
    global session

    if session is not None and not session["finished"]:
        try:
            if tracker is not None and tracker.is_recording():
                tracker.stop_recording()
                if session["current_image"] is not None:
                    collect_samples(session)
        except Exception as exc:
            print("Error while stopping the eye tracker:", exc)
        finish_session(session)

    root.destroy()

def show_done(canvas):
    """Thank-you screen, then close."""
    canvas.delete("all")
    show_text(canvas, ["Done. Thank you!"], size=28, spacing=0)
    root.after(3000, root.destroy)

def main():
    global tracker

    root.configure(bg=BG_COLOR, cursor="none")
    canvas = tk.Canvas(root, bg=BG_COLOR, highlightthickness=0, cursor="none")
    canvas.pack(fill="both", expand=True)
    root.bind("<Escape>", quit_experiment)
    root.focus_set()

    with hengam.EyeTracker(SCREEN_WIDTH, SCREEN_HEIGHT) as eye_tracker:
        tracker = eye_tracker

        ask_participant(canvas)
        root.mainloop()

if __name__ == "__main__":
    main()
