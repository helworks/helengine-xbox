"""Report candidate Xbox policy pins from the independent build and reviewed route."""
from hashlib import sha256
import json

from audit import BUILDS, PAIR, MENU_ELAPSED, SCENE_TICK, code_server, disc_package, witness
from events import encode, require
from media import digest
import record


def pins():
    """Check each mounted XBE and resolve all three code ranges before printing hashes."""
    require(record.ELAPSED==MENU_ELAPSED and witness.TICK==SCENE_TICK, 'review Xbox counter layout')
    require(type(record.FIRST_FRAME) is int and record.WINDOW[0]-1<=record.FIRST_FRAME<record.WINDOW[1],
            'measure and review the first menu hit in record.py')
    values = dict(firstFrame=record.FIRST_FRAME,armMenu=record.WINDOW[0],
                  armScene=record.SCENE_WINDOW[0],pairSha256=digest(PAIR/'pair.json'),
                  routeSha256=sha256(encode(record.INPUTS)).hexdigest(), products={})
    present = set()
    for version, image in code_server.media(BUILDS).items():
        executable = image.with_name('default.xbe')
        receipt = json.loads(image.with_name('receipt.json').read_bytes())
        hashes = {name:digest(image.with_name(name)) for name in ('default.xbe','main.exe','main.map')}
        require(receipt['variant']==version and hashes==receipt['products']
                and receipt['xbe_sha256']==hashes['default.xbe'], 'native receipt mismatch')
        values['products'][version] = hashes
        disc_package.verify(image,executable,content=PAIR/version/'staged-content')
        for symbol in [witness.MENU,witness.SCENE,witness.PRESENT]:
            address, code = witness.function(executable,symbol)
            require(code and witness.virtual(address,len(code)), 'missing code range')
            if symbol==witness.PRESENT:
                require(witness.gain(code)==(3 if version=='A' else 5), 'wrong Xbox gain')
                present.add(code)
        values['contentSha256' if version=='A' else 'contentBSha256'] = digest(image)
    require(len(present)==2 and values['contentSha256']!=values['contentBSha256'], 'identical variants')
    return values


if __name__ == '__main__':
    print(json.dumps(pins(),indent=2))
