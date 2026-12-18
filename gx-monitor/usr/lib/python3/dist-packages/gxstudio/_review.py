"""Read saved machine revisions through the same offline API as gx."""
from pathlib import Path

from gi.repository import GLib, Gtk

from gxtool import Failure, Project, analyze, diff, symbols


class ReviewWindow(Gtk.Window):
    def __init__(self, parent):
        super().__init__(title="GX 프로젝트 검토", transient_for=parent, default_width=820, default_height=590)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=18, margin_end=18, margin_top=16, margin_bottom=16)
        self.set_child(box)
        bar = Gtk.Box(spacing=8)
        box.append(bar)
        choose = Gtk.Button(label="프로젝트 폴더 열기", css_classes=["start"])
        choose.connect("clicked", self.choose, False)
        bar.append(choose)
        self.compare = Gtk.Button(label="변경본과 비교", sensitive=False)
        self.compare.connect("clicked", self.choose, True)
        bar.append(self.compare)
        self.status = Gtk.Label(label="저장된 파일 기준", xalign=1, hexpand=True, css_classes=["subtle"])
        bar.append(self.status)
        self.tabs = Gtk.Notebook(vexpand=True)
        box.append(self.tabs)
        self.tabs.set_visible(False)

    def choose(self, button, compare):
        dialog = Gtk.FileDialog(title="비교할 변경본" if compare else "프로젝트 폴더")
        dialog.select_folder(self, None, self.selected, compare)

    def selected(self, dialog, result, compare):
        try:
            path = dialog.select_folder_finish(result).get_path()
            if not path:
                raise ValueError("로컬 프로젝트 폴더를 선택하세요.")
            self.load(Path(path), compare)
        except GLib.Error as error:
            if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                Gtk.AlertDialog(message=str(error)).show(self)
        except (Failure, ValueError, OSError) as error:
            Gtk.AlertDialog(message="프로젝트를 열 수 없습니다.", detail=str(error)).show(self)

    def page(self, title, text):
        view = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                            left_margin=16, right_margin=16, top_margin=14, bottom_margin=14, pixels_below_lines=5)
        view.get_buffer().set_text(text)
        self.tabs.append_page(Gtk.ScrolledWindow(child=view), Gtk.Label(label=title))

    def load(self, path, compare):
        project = Project(path)
        if compare:
            result = diff(self.base, project)
            lines = [f"{self.base.path.name}  →  {path.name}    ·    {len(result['changes'])}건"]
            for change in result["changes"]:
                unit = change.get("unit", "")
                old = change.get("old", "미지정")
                new = change.get("new", "미지정")
                lines.extend(["", change["file"] + "  " + change["pointer"], f"{old} {unit}  →  {new} {unit}"])
            if self.tabs.get_n_pages() == 3:
                self.tabs.remove_page(2)
            self.page("변경 내역", "\n".join(lines))
            self.tabs.set_current_page(2)
            return

        info = project.inspect()
        lines = [f"{path.name}    ·    {project.model}    ·    {project.revision[:12]}"]
        for axis in info["axes"]:
            lines.extend(["", f"{axis['id']}    {axis['motion_module']} · {axis['axis_no']}축    →    {axis['amplifier']['id']}"])
            for domain in project.settings:
                entries, _ = project.parameters(domain, axis["id"])
                for item in entries.values():
                    value = item.get("value", "미지정")
                    lines.append(f"  {item['owner']:<14} {item['id']:<7} {value} {item['unit']}   {item['name']}")
        lines.extend(info["unsupported"])
        bodies = []
        for entry in info["programs"]:
            program = project.program(entry["name"])
            bodies.extend([f"{program['path']}    ·    {program['execution']}", program["source"]])
        for symbol in symbols(project):
            bodies.append(f"{symbol['qualified_name']}    {symbol['type']}    {', '.join(symbol['devices']) or '미할당'}")
        status = "검토용 사본"
        if not project.review:
            try:
                analyze(project)
                status = "프로젝트 검사 통과"
            except Failure as error:
                status = "검사 오류"
                lines.insert(1, f"{error.diagnostic['code']}  {error}")
        self.base = project
        self.status.set_text(f"{status}    ·    저장된 파일 기준")
        while self.tabs.get_n_pages():
            self.tabs.remove_page(0)
        self.page("축과 설정값", "\n".join(lines))
        self.page("ST와 라벨", "\n".join(bodies))
        self.tabs.set_visible(True)
        self.compare.set_sensitive(True)
