from pathlib import Path
p=Path('work/cross_app_stage/app/src/main.rs');s=p.read_text(encoding='utf-8-sig')
s=s.replace('struct Worker(Child,BufReader<std::process::ChildStdout>);', 'fn in_test()->bool{std::env::var_os("NOVA_TEST").map(|x|!x.is_empty()).unwrap_or(false)}\nstruct Worker(Child,BufReader<std::process::ChildStdout>);')
s=s.replace('std::env::var_os("NOVA_TEST").is_some()', 'in_test()').replace('std::env::var_os("NOVA_TEST").is_none()', '!in_test()')
s=s.replace('NovaRevealTest13','NovaStageRevealTest').replace('NovaReveal13','NovaStageReveal')
s=s.replace('std::env::set_var("NOVA_STAGE_PROFILE","ui-test");', '''let stamp=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).expect("clock").as_nanos();
        let name=format!("stage_{}_{}",std::process::id(),stamp);
        let profile=stage.join("profiles").join(&name);
        std::fs::create_dir_all(&profile).expect("staging profile");
        std::env::set_var("NOVA_STAGE_PROFILE",name);
        std::env::set_var("WEBVIEW2_USER_DATA_FOLDER",profile.join("webview"));''')
p.write_text(s,encoding='utf-8')
