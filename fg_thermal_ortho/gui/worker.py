# -*- coding: utf-8 -*-
import traceback

from qgis.PyQt.QtCore import QThread, pyqtSignal


class Worker(QThread):
    """func(worker) を別スレッドで実行する"""
    progress = pyqtSignal(float)
    message = pyqtSignal(str)
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, func, parent=None):
        super().__init__(parent)
        self.func, self._cancel = func, False

    def cancel(self):
        self._cancel = True

    def cancelled(self):
        return self._cancel

    def run(self):
        try:
            r = self.func(self)
        except MemoryError:
            self.failed.emit("メモリが不足しました。同時処理数を1にしてお試しください。")
        except Exception as e:  # noqa: BLE001 画面に理由を出す
            self.message.emit(traceback.format_exc())
            self.failed.emit(str(e) or type(e).__name__)
        else:
            self.done.emit(r)
