// Links a value in the field list to the characters it was drawn from. The anchor works without
// this file; what it adds is making the target obvious once you have jumped to it, because a
// highlighted range inside a wall of contract text is easy to lose.
document.querySelectorAll(".value[data-target]").forEach((link) => {
  link.addEventListener("click", (event) => {
    const target = document.getElementById(link.dataset.target);
    if (!target) return;

    event.preventDefault();
    document.querySelectorAll("mark.active").forEach((m) => m.classList.remove("active"));
    target.classList.add("active");
    target.scrollIntoView({ behavior: "smooth", block: "center" });
  });
});

// Hovering a field dims every span that is not its evidence, which is the quickest way to see
// that a value really is anchored to one place in the document.
document.querySelectorAll(".field[data-field]").forEach((row) => {
  const name = row.dataset.field;
  const marks = document.querySelectorAll(`mark[data-fields~="${name}"]`);

  row.addEventListener("mouseenter", () => {
    document.getElementById("document").classList.add("focusing");
    marks.forEach((mark) => mark.classList.add("focused"));
  });
  row.addEventListener("mouseleave", () => {
    document.getElementById("document").classList.remove("focusing");
    marks.forEach((mark) => mark.classList.remove("focused"));
  });
});
