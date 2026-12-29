import asyncio
from pathlib import Path
import sys
import unittest

from deskmate.worker import Worker
from deskmate.hub import MirrorError


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.events=[];self.disconnected=[]
        async def approval(message):return {'decision':'decline'}
        self.worker=Worker('A',[sys.executable,str(Path(__file__).with_name('fake_backend.py'))],
                           on_event=self.events.append,on_request=approval,
                           on_disconnect=lambda:self.disconnected.append(True),timeout=3)
        await self.worker.start({'clientInfo':{'name':'test','version':'0'}})

    async def asyncTearDown(self):
        await self.worker.close()

    async def test_simultaneous_request_ids_do_not_cross(self):
        values=await asyncio.gather(*(self.worker.call('echo',{'number':i}) for i in range(30)))
        self.assertEqual([x['number'] for x in values],list(range(30)))

    async def test_server_approval_roundtrip_does_not_block_reader(self):
        result=await self.worker.call('reverse',{})
        self.assertEqual(result,{'decision':{'decision':'decline'}})

    async def test_notifications_are_observed(self):
        await self.worker.call('notify',{})
        self.assertEqual(self.events[-1]['params']['status']['type'],'idle')

    async def test_process_exit_fails_pending_request(self):
        with self.assertRaises(MirrorError):
            await self.worker.call('crash',{})
        self.assertTrue(self.disconnected)


if __name__=='__main__':unittest.main()
