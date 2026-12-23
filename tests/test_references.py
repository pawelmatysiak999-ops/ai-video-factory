import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from ai_video_factory.art_direction import (CHARACTER,PALETTE,draw_actor,import_style_references,load_profile,
    profile_path,verified_references,flat_palette,compose_art_shot)
from ai_video_factory.assets import add_asset
from ai_video_factory.media import export_video
from ai_video_factory.reference_generation import reference_workflow,create_style_test,generate_reference_selected
from ai_video_factory.service import compose_selected,generate_selected
from ai_video_factory.store import ROOT,asset_by_id,resolve


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.profile_patch=patch("ai_video_factory.art_direction.PROFILES",self.base/"profiles")
        self.profile_patch.start()
        sources=[]
        for i in range(2):
            p=self.base/f"ref{i}.png"
            Image.new("RGB",(1280,720),["white","#DDDDDD"][i]).save(p)
            sources.append(p)
        self.profile=import_style_references(sources)

    def tearDown(self):
        self.profile_patch.stop()
        self.temp.cleanup()

    def test_actual_reference_dataflow_reaches_sampler(self):
        graph=reference_workflow("new composition","photo",42,["ref1.png","ref2.png"],"layout.png",self.profile)
        reached=set()
        def visit(ident):
            if ident in reached:return
            reached.add(ident)
            for value in graph[ident]["inputs"].values():
                if isinstance(value,list) and len(value)==2 and isinstance(value[0],str) and value[0] in graph:
                    visit(value[0])
        visit("9")
        self.assertTrue({"13","30","31","61","10","11","16","15"}.issubset(reached))
        self.assertEqual(graph["13"]["inputs"]["weight_type"],"style transfer")
        self.assertEqual(graph["13"]["inputs"]["combine_embeds"],"average")
        self.assertEqual(graph["4"]["inputs"]["ckpt_name"],"sd_xl_base_1.0.safetensors")
        with self.assertRaises(ValueError):reference_workflow("x","",0,[],"layout",self.profile)

    def test_unapproved_or_changed_reference_is_not_accepted(self):
        self.assertEqual(len(verified_references(self.profile)),2)
        self.profile["references"][0]["approved"]=False
        self.assertEqual(len(verified_references(self.profile)),1)
        file=profile_path()/self.profile["references"][1]["file"]
        file.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"zmienił"):
            verified_references(self.profile)

    def test_face_pixels_identical_across_all_poses(self):
        heads=[]
        poses=[("clipboard",0),("kneel",75),("cart",0),("seated",65)]
        all_images=[]
        for pose,shift in poses:
            image=draw_actor(pose)
            heads.append(hashlib.sha256(image.crop((230,220+shift,350,340+shift)).tobytes()).hexdigest())
            all_images.append(hashlib.sha256(image.tobytes()).hexdigest())
        self.assertEqual(len(set(heads)),1,"Pose changes must not change the original face")
        self.assertEqual(len(set(all_images)),4,"The four poses must actually differ")

    def test_fixed_palette_and_atomic_pose_composition(self):
        image=flat_palette(Image.linear_gradient("L").resize((200,100)).convert("RGB"))
        allowed={tuple(bytes.fromhex(c[1:])) for c in PALETTE.values()}
        self.assertTrue({c for n,c in image.getcolors(20000)}.issubset(allowed))
        path,p=create_style_test(base=self.base)
        shot=p["shots"][0]
        bg=add_asset(path,p,Image.new("RGB",(1280,720),"white"),"approved test bg","background","unit-test",is_test=True,approved=True)
        shot["background_asset_id"]=bg["id"]
        self.assertFalse(compose_selected(path,p,[shot["id"]]))
        with Image.open(resolve(path,shot["image"])) as image:self.assertEqual(image.size,(1920,1080))
        metadata=shot["image_metadata"]
        self.assertEqual(metadata["character_id"],CHARACTER["id"])
        self.assertIn("atomically",metadata["grip_groups"])
        self.assertEqual(len(p["shots"]),4)
        self.assertFalse(p["exports"])

    def test_no_film_or_large_batch_before_user_approval(self):
        path,p=create_style_test(base=self.base)
        with self.assertRaisesRegex(ValueError,"zatwierdzeniu"):
            export_video(path,p)
        p["shots"].append(dict(p["shots"][0],id="S005"))
        with self.assertRaisesRegex(ValueError,"cztery"):
            generate_reference_selected(path,p,["S001"],{"comfy_url":"http://127.0.0.1:8188"})

    def test_legacy_and_reference_dispatch_stay_separate(self):
        path,p=create_style_test(base=self.base)
        with patch("ai_video_factory.reference_generation.generate_reference_selected",return_value=[]) as reference:
            self.assertEqual(generate_selected(path,p,["S001"],{}),[])
            self.assertEqual(reference.call_count,1)


if __name__=="__main__":unittest.main(verbosity=2)
