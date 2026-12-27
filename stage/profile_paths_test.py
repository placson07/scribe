import tempfile,os
from pathlib import Path
from recovery import validate_profile_paths
with tempfile.TemporaryDirectory(prefix='nova-stage-guard-') as td:
 root=Path(td);profile=root/'profile';profile.mkdir();target=root/'other';target.mkdir()
 validate_profile_paths(profile)
 link=profile/'takes'
 try:
  os.symlink(target,link,target_is_directory=True)
 except OSError:
  print('SKIP directory-link guard: link creation unavailable')
 else:
  try:
   try:validate_profile_paths(profile);raise AssertionError('link accepted')
   except OSError:pass
  finally:link.unlink()
  print('PASS profile rejects linked audio directory')
