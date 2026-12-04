from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
import pandas as pd
from matplotlib import patheffects
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib.patches import Circle
from PIL import Image


PROJECT_DIR = Path(__file__).resolve().parent
SCREEN_WIDTH = 1920
SCREEN_HEIGHT = 1080
AOI_RADIUS_PX = 30
PREVIEW_MARGIN = 120


def load_recording(path):
    samples = pd.read_csv(path, dtype={"valid": bool}, float_precision="round_trip")
    participant = samples["participant"].iloc[0]
    log_path = path.with_name(f"experiment_log_{participant}.csv")
    images = pd.read_csv(log_path).sort_values("order").reset_index(drop=True)
    return samples, images


def save_corrected_csv(path, samples, dx, dy):
    output = path.with_name(f"fixed_{path.name}")
    corrected = samples.copy()
    corrected["x"] += dx
    corrected["y"] += dy
    with output.open("x", encoding="utf-8", newline="") as file:
        corrected.to_csv(file, index=False)
    return output


class GazeCorrectionWindow:
    def __init__(self, window):
        self.window = window
        self.path = None
        self.points = None
        self.dx = tk.IntVar()
        self.dy = tk.IntVar()
        self.show_original = tk.BooleanVar()
        self.show_aoi = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Open a participant's gaze CSV to get started.")

        window.title("Gaze correction")
        window.geometry("950x760")
        window.minsize(680, 560)

        navigation = ttk.Frame(window, padding=8)
        navigation.pack(fill="x")
        ttk.Button(navigation, text="Open gaze CSV", command=self.open_csv).pack(side="left")
        self.previous = ttk.Button(navigation, text="Previous", command=lambda: self.move_image(-1))
        self.previous.pack(side="left", padx=(8, 0))
        self.image_menu = ttk.Combobox(navigation, state="disabled", width=33)
        self.image_menu.pack(side="left", expand=True, fill="x", padx=8)
        self.image_menu.bind("<<ComboboxSelected>>", self.show_image)
        self.next = ttk.Button(navigation, text="Next", command=lambda: self.move_image(1))
        self.next.pack(side="left")

        controls = ttk.Frame(window, padding=8)
        controls.pack(side="bottom", fill="x")
        controls.columnconfigure(0, weight=1)
        controls.columnconfigure(1, weight=1)
        for column, (label, maximum, offset) in enumerate([
            ("X offset (px, positive right)", SCREEN_WIDTH, self.dx),
            ("Y offset (px, positive down)", SCREEN_HEIGHT, self.dy),
        ]):
            slider = tk.Scale(
                controls, label=label, from_=-maximum, to=maximum, orient="horizontal",
                variable=offset, command=self.update_preview, resolution=1, takefocus=True,
            )
            slider.bind("<Button-1>", lambda event: event.widget.focus_set())
            slider.bind("<Left>", lambda event: self.adjust_slider(event.widget, -1))
            slider.bind("<Right>", lambda event: self.adjust_slider(event.widget, 1))
            slider.grid(row=0, column=column, sticky="ew", padx=4)
        ttk.Checkbutton(
            controls, text="Show original positions", variable=self.show_original,
            command=self.update_preview,
        ).grid(row=1, column=0, sticky="w")
        ttk.Button(controls, text="Reset offsets", command=self.reset_offsets).grid(row=1, column=0)
        ttk.Checkbutton(
            controls, text="Show target AOI", variable=self.show_aoi,
            command=self.update_preview,
        ).grid(row=1, column=1, sticky="w")
        self.save = ttk.Button(controls, text="Save corrected CSV", command=self.save_csv)
        self.save.grid(row=1, column=1, sticky="e")
        ttk.Label(controls, textvariable=self.status).grid(row=2, column=0, columnspan=2, sticky="w")

        figure = Figure(layout="constrained")
        self.axes = figure.add_subplot()
        self.axes.set_axis_off()
        self.canvas = FigureCanvasTkAgg(figure, master=window)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        for button in (self.previous, self.next, self.save):
            button.state(["disabled"])

    def adjust_slider(self, slider, step):
        slider.set(slider.get() + step)
        return "break"

    def open_csv(self):
        selected = filedialog.askopenfilename(
            parent=self.window, title="Open gaze CSV", initialdir=PROJECT_DIR / "results",
            filetypes=[("Gaze recordings", "gaze_data_*.csv"), ("CSV files", "*.csv")],
        )
        if not selected:
            return
        path = Path(selected)
        try:
            samples, images = load_recording(path)
        except (OSError, ValueError, KeyError) as error:
            messagebox.showerror("Could not open recording", str(error), parent=self.window)
            return

        self.path, self.samples, self.images = path, samples, images
        self.points = None
        self.reset_offsets()
        self.window.title(f"Gaze correction — {path.name}")
        self.image_menu.configure(state="readonly", values=[
            f"{row.order:02d} · {row.theme} ({row.version})" for row in images.itertuples()
        ])
        self.image_menu.current(0)
        self.save.state(["!disabled"])
        self.show_image()

    def move_image(self, step):
        self.image_menu.current(self.image_menu.current() + step)
        self.show_image()

    def show_image(self, event=None):
        index = self.image_menu.current()
        row = self.images.iloc[index]
        self.previous.configure(state="normal" if index > 0 else "disabled")
        self.next.configure(state="normal" if index < len(self.images) - 1 else "disabled")

        left, top = row.img_x_px, row.img_y_px
        right, bottom = left + row.disp_w, top + row.disp_h
        self.axes.clear()
        image_path = PROJECT_DIR / row.version / f"{row.theme}.png"
        with Image.open(image_path) as image:
            self.axes.imshow(image.convert("RGB"), extent=(left, right, bottom, top))
        self.axes.set_xlabel("Screen X (px)")
        self.axes.set_ylabel("Screen Y (px)")
        valid = self.samples["valid"] & self.samples["order"].eq(row.order)
        coordinates = self.samples.loc[valid, ["x", "y"]].to_numpy()
        self.points = coordinates[np.isfinite(coordinates).all(axis=1)]
        self.scatter = self.axes.scatter([], [], s=10, color="deepskyblue", alpha=0.45)
        self.aoi = Circle(
            (row.marker_cx_scr, row.marker_cy_scr), AOI_RADIUS_PX,
            fill=False, edgecolor="white", linestyle="--", linewidth=2, zorder=3,
        )
        self.aoi.set_path_effects([patheffects.withStroke(linewidth=4, foreground="black")])
        self.axes.add_patch(self.aoi)
        self.axes.set_xlim(left - PREVIEW_MARGIN, right + PREVIEW_MARGIN)
        self.axes.set_ylim(bottom + PREVIEW_MARGIN, top - PREVIEW_MARGIN)
        self.status.set(f"Image {index + 1} of {len(self.images)}  ·  {len(self.points)} valid samples")
        self.update_preview()

    def update_preview(self, value=None):
        if self.points is None:
            return
        offset = (0, 0) if self.show_original.get() else (self.dx.get(), self.dy.get())
        shifted = self.points + offset
        self.scatter.set_offsets(shifted)
        self.aoi.set_visible(self.show_aoi.get())
        self.canvas.draw_idle()

    def reset_offsets(self):
        self.dx.set(0)
        self.dy.set(0)
        self.show_original.set(False)
        self.update_preview()

    def save_csv(self):
        dx, dy = self.dx.get(), self.dy.get()
        try:
            output = save_corrected_csv(self.path, self.samples, dx, dy)
        except FileExistsError as error:
            messagebox.showinfo("CSV already exists", Path(error.filename).name, parent=self.window)
            return
        except OSError as error:
            messagebox.showerror("Could not save CSV", str(error), parent=self.window)
            return
        self.status.set(f"Saved {output.name}")


if __name__ == "__main__":
    window = tk.Tk()
    GazeCorrectionWindow(window)
    window.mainloop()
