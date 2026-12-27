from pathlib import Path
p=Path('work/cross_app_stage/speech21.py');s=p.read_text(encoding='utf-8-sig');s=s.replace("if os.getenv('NOVA_TEST'):\n    keys.config = Path(os.environ['NOVA_TEST']).with_suffix('.settings')", "keys.config = profile / 'preferences.json'\ncontrols.autostart = lambda enable=None: False") ;p.write_text(s,encoding='utf-8')
p=Path('work/cross_app_stage/app/src/main.rs');s=p.read_text(encoding='utf-8-sig');s=s.replace('Local\\\\NovaLabPhase11','Local\\\\NovaStageFrontend');s=s.replace('Local\\\\NovaLabVersion191','Local\\\\NovaStageVersion');start=s.index('    if std::env::var_os("NOVA_TEST").is_none(){\n        let home=');end=s.index('\n    {\n        std::env::set_var("WEBVIEW2',start);s=s[:start]+'''    {
        let stage=std::path::Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let workspace=stage.parent().unwrap().parent().unwrap();
        std::env::set_var("NOVA_WORKER",stage.join("speech21.py"));
        std::env::set_var("NOVA_PY",workspace.parent().unwrap().join("wja/work/bench/Scripts/python.exe"));
        std::env::set_var("NOVA_STAGE_PROFILE","ui-test");
    }''' + s[end:];p.write_text(s,encoding='utf-8')
p=Path('work/cross_app_stage/app/tauri.conf.json');s=p.read_text().replace('Nova   /   Local dictation','Nova STAGING / Isolated test').replace('local.nova.phase11','local.nova.staging');p.write_text(s)
