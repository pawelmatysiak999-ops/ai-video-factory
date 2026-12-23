from __future__ import annotations

import uuid
from PIL import Image, ImageOps

from .art_direction import PROFILE_ID, SCENES, file_hash, profile_path, project_profile, save_profile
from .reference_generation import change_pose,contact_sheet,create_style_test,generate_reference_selected
from .store import load_project,project_lock,resolve,save_project


def render_style_tab(st,path,p,cfg,do_job,notify_errors):
    if (profile_path() / "profile.json").is_file() and st.button("Nowy test stylu · tylko 4 kadry"):
        new_path,_=create_style_test()
        st.session_state["active_project"]=str(new_path)
        st.rerun()
    profile_id = p.get("art_profile_id")
    if not profile_id:
        st.info("Opis stylu projektu wpiszesz w Ustawieniach, a referencje postaci dodasz w Bibliotece.")
        return
    try:
        profile, folder = project_profile(path, profile_id)
    except OSError:
        st.info("Profil stylu nie został jeszcze przygotowany.")
        return
    st.subheader(profile["name"] + " · referencje i pozy")
    st.caption(f"{profile['checkpoint']} · {profile['steps']} kroki · IP-Adapter style transfer")
    st.write("Paleta: " + " · ".join(profile["palette"].values()))
    with st.expander("Zatwierdzone referencje samego stylu"):
        st.caption("Te obrazy sterują kreską tła. Zmiany referencji zapisują się w tym projekcie.")
        for i in range(0,len(profile["references"]),3):
            for col,ref in zip(st.columns(3),profile["references"][i:i+3]):
                file=resolve(folder,ref["file"])
                if file.is_file():
                    col.image(str(file),width="stretch")
                else:
                    col.warning("Brak pliku referencji.")
                col.caption(f"{ref['id']} · {'zatwierdzona do stylu' if ref['approved'] else 'wyłączona'} · {ref['sha256'][:12]}")
                if col.button("Wyłącz referencję" if ref["approved"] else "Zatwierdź referencję",key="ref_approval_"+p["id"]+"_"+ref["id"]):
                    try:
                        with project_lock(path):
                            current, local = project_profile(path, profile_id, snapshot=True)
                            next(r for r in current["references"] if r["id"] == ref["id"])["approved"] = not ref["approved"]
                            save_profile(current, local)
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
        with st.form("new_style_reference_"+p["id"],clear_on_submit=True):
            upload=st.file_uploader("Dodaj własną referencję stylu",type=["png","jpg","jpeg","webp"])
            approved=st.checkbox("Zatwierdzam ten obraz jako referencję samego stylu")
            if st.form_submit_button("Dodaj zatwierdzoną referencję"):
                try:
                    if upload is None or not approved:raise ValueError("Wybierz plik i zatwierdź jego użycie jako referencji stylu.")
                    with project_lock(path), Image.open(upload) as image:
                        current, local = project_profile(path, profile_id, snapshot=True)
                        ident="ref-"+uuid.uuid4().hex[:10]
                        target=local/"references"/(ident+".png")
                        target.parent.mkdir(parents=True, exist_ok=True)
                        ImageOps.exif_transpose(image).convert("RGB").save(target)
                        current["references"].append({"id":ident,"file":target.relative_to(local).as_posix(),"sha256":file_hash(target),"approved":True,"role":"style_only","approval_source":"user action in app","identity_use":False,"composition_use":False})
                        save_profile(current, local)
                    st.rerun()
                except Exception as exc:st.error(str(exc))
    with st.expander("Siła stylu i ustawienia"):
        with st.form("style_settings_"+p["id"]):
            weight=st.slider("Siła obrazów referencyjnych",0.1,1.4,float(profile["weight"]),step=0.05)
            denoise=st.slider("Swoboda względem szkicu układu",0.2,0.85,float(profile["denoise"]),step=0.01)
            if st.form_submit_button("Zapisz ustawienia stylu"):
                try:
                    with project_lock(path):
                        current, local = project_profile(path, profile_id, snapshot=True)
                        current.update(weight=weight, denoise=denoise)
                        save_profile(current, local)
                    st.success("Zapisano ustawienia stylu tego projektu.")
                except Exception as exc:
                    st.error(str(exc))
    if profile_id != PROFILE_ID or not p["shots"]:
        return
    st.warning("To cztery ilustracje do oceny. Eksport filmu pozostaje zablokowany do zatwierdzenia przejścia do produkcji.")
    selected=st.multiselect("Kadry referencyjne do ponowienia",[s["id"] for s in p["shots"]],default=[s["id"] for s in p["shots"]],key="ref_batch_"+p["id"])
    if st.button("Wygeneruj zaznaczone kadry z referencjami",disabled=not selected):
        errors=do_job(path,lambda current,cb:generate_reference_selected(path,current,selected,cfg,cb))
        if errors is not None:notify_errors(errors)
        p=load_project(path)
        if not errors:contact_sheet(path,p)
    for start in range(0,len(p["shots"]),2):
        for col,shot in zip(st.columns(2),p["shots"][start:start+2]):
            if shot.get("image"):col.image(str(resolve(path,shot["image"])),caption=f"{shot['id']} · {shot['visual_note']} · {shot['pose']}",width="stretch")
            else:col.info(f"{shot['id']}: {shot['status']}")
    with st.expander("Zmień pozę i interakcję z przedmiotem"):
        labels={s["pose"]:s["title"] for s in SCENES}
        shot_id=st.selectbox("Kadr do zmiany pozy",[s["id"] for s in p["shots"]])
        shot=next(s for s in p["shots"] if s["id"]==shot_id)
        pose=st.selectbox("Poza z biblioteki Mara",list(labels),index=list(labels).index(shot["pose"]),format_func=labels.get)
        if st.button("Zastosuj pozę i przelicz kompozycję"):
            try:
                with project_lock(path):
                    current=load_project(path)
                    shot=next(s for s in current["shots"] if s["id"]==shot_id)
                    change_pose(path,current,shot,pose)
                    from .art_direction import compose_art_shot
                    compose_art_shot(path,current,shot)
                st.rerun()
            except Exception as exc:st.error(str(exc))
    with st.form("approve_style_test"):
        accepted=st.checkbox("Zatwierdzam te kadry i styl do kolejnego etapu produkcji")
        if st.form_submit_button("Zapisz zatwierdzenie stylu"):
            if not accepted:st.error("Zaznacz zatwierdzenie, jeśli akceptujesz kierunek wizualny.")
            elif not all(s["status"]=="ready" for s in p["shots"]):st.error("Najpierw przygotuj wszystkie cztery kadry.")
            else:
                with project_lock(path):
                    p["production_approved"]=True
                    save_project(path,p)
                st.success("Zapisano zgodę na kolejny etap. Żaden film nie jest uruchamiany automatycznie.")
