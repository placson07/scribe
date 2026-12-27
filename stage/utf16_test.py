from keys21 import _utf16_index
assert _utf16_index('A😀B',0)==0
assert _utf16_index('A😀B',1)==1
assert _utf16_index('A😀B',3)==2
assert _utf16_index('A😀B',4)==3
for offset in (-1,2,5):
 try:_utf16_index('A😀B',offset)
 except (ValueError,UnicodeError):pass
 else:raise AssertionError('invalid UTF-16 caret accepted')
print('PASS UTF-16 caret offsets, supplementary characters and split surrogate rejection')
