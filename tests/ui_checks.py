from pathlib import Path
import os
import sys
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM']='offscreen'
root=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/'src'))
from PySide6.QtCore import QTimer,QUrl
from PySide6.QtGui import QFontDatabase,QFont
from PySide6.QtWidgets import QApplication,QFileDialog
from main import MainWindow,STYLE,EXAMPLE
from presets import DEFAULT,read_json,write_json


def run():
    state=root/'data/state.json';saved=state.read_bytes() if state.exists() else None
    app=QApplication([])
    for name in ('segoeui.ttf','segoeuib.ttf'):
        QFontDatabase.addApplicationFont(str(Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'/name))
    app.setFont(QFont('Segoe UI',10));app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=MainWindow();report={'checks':[]}
    try:
        w.apply_preset(DEFAULT)
        assert w.voice_combo.currentData()=='ru-RU-DmitryNeural' and w.rate.value()==-23
        report['checks'].append('default_voice_and_speed')
        source=root/'tests/UI-input.txt';source.write_text(EXAMPLE,encoding='utf-8')
        w.editor.document().setModified(False)
        with patch.object(QFileDialog,'getOpenFileName',return_value=(str(source),'')):
            w.open_text()
        assert w.editor.toPlainText()==EXAMPLE
        w.editor.appendPlainText('Добавлено в редакторе.')
        target=root/'tests/UI-output.txt'
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(target),'')):
            w.save_text()
        assert target.read_text(encoding='utf-8')==w.editor.toPlainText()
        assert source.read_text(encoding='utf-8')==EXAMPLE
        report['checks']+=['txt_import','editor_and_txt_export','source_txt_unchanged']
        w.apply_preset(read_json(root/'presets/Дмитрий-сравнение.json'))
        target=root/'tests/UI-preset.json'
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(target),'')):
            w.save_preset()
        w.apply_preset(DEFAULT)
        with patch.object(QFileDialog,'getOpenFileName',return_value=(str(target),'')):
            w.import_preset()
        assert len(w.variants)==2
        report['checks'].append('ui_json_round_trip_with_variants')
        w.editor.setPlainText(EXAMPLE);w.filename.setText('Моя озвучка')
        w.show();app.processEvents();w.grab().save(str(root/'tests/UI-Edge.png'))
        w.apply_preset(read_json(root/'presets/Руслан-локальный.json'))
        assert w.engine_pages.currentIndex()==1
        app.processEvents();w.grab().save(str(root/'tests/UI-Piper.png'))
        report['checks'].append('engine_specific_settings_switch')
        audio=next((root/'tests/source-audio').glob('Дмитрий*.mp3'))
        w.audio_output.setVolume(0)
        w.player.setSource(QUrl.fromLocalFile(str(audio)))
        w.player.play()
        QTimer.singleShot(1200,app.quit)
        app.exec()
        assert w.player.duration()>0,w.player.errorString()
        report['checks'].append('integrated_mp3_player')
        w.player.stop();w.close()
        report['status']='PASS'
    finally:
        if saved is not None:state.write_bytes(saved)
        else:state.unlink(missing_ok=True)
    write_json(root/'tests/ui-report.json',report)
    print(report)


if __name__=='__main__':run()
