//! GTK4 native GUI port based on the previously approved BAM Wave Link
//! Classic → GNOME interface. No alternative redesign or simulated meters.
//!
//! This alpha window edits/persists channel names, app associations, linked
//! Monitor/Stream faders and masters. Until DSP and the live routing service
//! share an IPC/control state, these values are UI preferences only.
//! The existing Python BAM services and physical audio are never changed.
use bam_core::{
    channel_registry::{Channel,Registry},
    channel_storage::ChannelStore,
    ui_state::{Fader,UiSettings},
};
use gtk4 as gtk;
use gtk::{gdk,glib,prelude::*};
use std::{
    cell::{Cell,RefCell},
    path::PathBuf,
    rc::Rc,
    time::Duration,
};

const CARD_WIDTH:i32=165;
const CARD_HEIGHT:i32=390;
const FADER_HEIGHT:i32=180;
const MAX_VISIBLE_CHANNELS:usize=8;
const CSS:&str=include_str!("../../ui/wave-link-gnome.css");

struct UiData {
    registry:Registry,
    controls:UiSettings,
    root:PathBuf,
}
impl UiData {
    fn open()->Result<Self,Box<dyn std::error::Error>> {
        let base=std::env::var_os("XDG_STATE_HOME").map(PathBuf::from).unwrap_or_else(||{
            PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join(".local/state")
        });
        let root=base.join("bam-rust-gtk-alpha");
        let registry=match ChannelStore::new(&root).load()? {
            Some(v)=>v,
            None=>{
                let mut r=Registry::new();
                r.create("Música").expect("default channel");
                r.create("Navegador").expect("default channel");
                r
            }
        };
        let controls=UiSettings::load(&root.join("ui-controls-v1.bam"))?;
        Ok(Self{registry,controls,root})
    }
    fn save(&self)->Result<(),Box<dyn std::error::Error>> {
        ChannelStore::new(&self.root).save(&self.registry)?;
        self.controls.save(&self.root.join("ui-controls-v1.bam"))?;
        Ok(())
    }
}
#[derive(Clone)]
struct UiContext {
    data:Rc<RefCell<UiData>>,
    pending_save:Rc<RefCell<Option<glib::SourceId>>>,
    feedback:gtk::Label,
}
impl UiContext {
    fn save_later(&self) {
        if let Some(id)=self.pending_save.borrow_mut().take(){id.remove();}
        let ctx=self.clone();
        let id=glib::timeout_add_local_once(Duration::from_millis(350),move||{
            ctx.pending_save.borrow_mut().take();
            if let Err(e)=ctx.data.borrow().save(){
                ctx.feedback.set_text(&format!("Falha ao salvar preferências: {e}"));
                ctx.feedback.add_css_class("bam-foot-error");
            } else {
                ctx.feedback.set_text("Preferências guardadas • áudio ainda não conectado");
                ctx.feedback.remove_css_class("bam-foot-error");
            }
        });
        *self.pending_save.borrow_mut()=Some(id);
    }
    fn save_now(&self) {
        if let Some(id)=self.pending_save.borrow_mut().take(){id.remove();}
        if let Err(e)=self.data.borrow().save() {
            self.feedback.set_text(&format!("Falha ao salvar: {e}"));
            self.feedback.add_css_class("bam-foot-error");
        } else {
            self.feedback.set_text("Preferências guardadas • áudio ainda não conectado");
            self.feedback.remove_css_class("bam-foot-error");
        }
    }
    fn error(&self,message:impl AsRef<str>) {
        self.feedback.set_text(message.as_ref());
        self.feedback.add_css_class("bam-foot-error");
    }
}
fn row(spacing:i32)->gtk::Box {gtk::Box::new(gtk::Orientation::Horizontal,spacing)}
fn col(spacing:i32)->gtk::Box {gtk::Box::new(gtk::Orientation::Vertical,spacing)}
fn label(value:&str,style:&str)->gtk::Label {
    let l=gtk::Label::new(Some(value));
    l.set_xalign(0.);
    l.add_css_class(style);
    l
}
fn icon_button(name:&str,tip:&str)->gtk::Button {
    let b=gtk::Button::from_icon_name(name);
    b.set_tooltip_text(Some(tip));
    b.add_css_class("bam-icon-button");
    b
}
fn app_icon(app:&str)->gtk::Image {
    // Compact GNOME theme icon; never substitute a big app initial.
    let icon=match app.to_ascii_lowercase().as_str(){
        "vlc"=>"vlc",
        "zen"|"firefox"|"chromium"|"chrome"=>"web-browser-symbolic",
        "discord"|"teams"=>"audio-headset-symbolic",
        "spotify"=>"audio-x-generic-symbolic",
        _=>"application-x-executable-symbolic",
    };
    let image=gtk::Image::from_icon_name(icon);
    image.set_pixel_size(15);
    image
}
fn prompt(
    parent:&gtk::ApplicationWindow,title:&str,description:&str,initial:&str,
    accept:impl Fn(String)+'static
) {
    let win=gtk::Window::builder().title(title).transient_for(parent)
        .modal(true).default_width(350).resizable(false).build();
    let body=col(12);
    body.set_margin_start(18);body.set_margin_end(18);
    body.set_margin_top(18);body.set_margin_bottom(18);
    let instructions=label(description,"bam-dialog-copy");
    instructions.set_wrap(true);
    body.append(&instructions);
    let entry=gtk::Entry::new();
    entry.set_text(initial);
    entry.add_css_class("bam-input");
    body.append(&entry);
    let actions=row(9);
    actions.set_halign(gtk::Align::End);
    let cancel=gtk::Button::with_label("Cancelar");
    cancel.add_css_class("bam-small-button");
    let save=gtk::Button::with_label("Aplicar");
    save.add_css_class("bam-small-button");
    actions.append(&cancel);
    actions.append(&save);
    body.append(&actions);
    win.set_child(Some(&body));
    let cancel_win=win.clone();
    cancel.connect_clicked(move |_|cancel_win.close());
    let apply_win=win.clone();
    let apply_entry=entry.clone();
    save.connect_clicked(move |_|{
        accept(apply_entry.text().to_string());
        apply_win.close();
    });
    win.present();
    entry.grab_focus();
}
fn meter_vertical()->gtk::Box {
    let meter=col(0);
    meter.add_css_class("bam-meter-track");
    meter.set_size_request(11,FADER_HEIGHT);
    meter.set_tooltip_text(Some("Medidor indisponível: captura PCM ainda não conectada à interface Rust."));
    meter
}
fn pair_fader(title:&str,value:f32)->(gtk::Box,gtk::Scale,gtk::Label){
    let outer=col(7);
    outer.set_hexpand(true);
    outer.set_vexpand(true);
    outer.set_size_request(66,-1);
    let t=label(title,"bam-fader-legend");
    t.set_xalign(0.5);
    outer.append(&t);
    let pair=row(5);
    pair.set_halign(gtk::Align::Center);
    pair.set_vexpand(true);
    let scale=gtk::Scale::with_range(gtk::Orientation::Vertical,0.,100.,1.);
    scale.set_inverted(true);
    scale.set_draw_value(false);
    scale.set_size_request(24,FADER_HEIGHT);
    scale.set_vexpand(true);
    scale.set_halign(gtk::Align::Center);
    scale.add_css_class("bam-fader");
    scale.set_value(f64::from(value)*100.);
    pair.append(&scale);
    pair.append(&meter_vertical());
    outer.append(&pair);
    let number=label(&format!("{}%",(value*100.).round() as i32),"bam-number");
    number.set_xalign(0.5);
    outer.append(&number);
    (outer,scale,number)
}
fn fader_change(
    ctx:&UiContext,id:u64,bus:Fader,changed:&gtk::Scale,
    monitor:&gtk::Scale,stream:&gtk::Scale,
    monitor_value:&gtk::Label,stream_value:&gtk::Label,
    guard:&Cell<bool>,
) {
    if guard.replace(true){return;}
    let (m,s)={
        let mut state=ctx.data.borrow_mut();
        let controls=state.controls.channel_mut(id);
        controls.set_fader(bus,(changed.value()/100.) as f32);
        (controls.monitor,controls.stream)
    };
    monitor.set_value(f64::from(m)*100.);
    stream.set_value(f64::from(s)*100.);
    monitor_value.set_text(&format!("{}%",(m*100.).round() as i32));
    stream_value.set_text(&format!("{}%",(s*100.).round() as i32));
    guard.set(false);
    ctx.save_later();
}
fn build_card(
    channel:Channel,ctx:&UiContext,cards:&gtk::Box,
    parent:&gtk::ApplicationWindow,
)->gtk::Box {
    let c=col(8);
    c.add_css_class("bam-channel");
    c.set_size_request(CARD_WIDTH,CARD_HEIGHT);
    c.set_halign(gtk::Align::Start);
    c.set_valign(gtk::Align::Start);
    let header=row(6);
    header.add_css_class("bam-channel-header");
    let titles=col(2);
    titles.set_hexpand(true);
    let name=label(&channel.title,"bam-app-label");
    name.set_ellipsize(gtk::pango::EllipsizeMode::End);
    name.set_max_width_chars(16);
    name.set_tooltip_text(Some(&format!("Nome personalizado: {}",channel.title)));
    titles.append(&name);
    let apps=row(3);
    apps.add_css_class("bam-channel-apps");
    for app in &channel.applications {
        let app_button=gtk::Button::new();
        app_button.add_css_class("bam-channel-app-icon");
        app_button.set_tooltip_text(Some(&format!("Desvincular aplicativo {app}")));
        app_button.set_child(Some(&app_icon(app)));
        let app_name=app.clone();
        let state=ctx.clone();
        let cards=cards.clone();
        let window=parent.clone();
        app_button.connect_clicked(move |_|{
            if let Err(error)=state.data.borrow_mut().registry.unassign(&app_name) {
                state.error(format!("Não foi possível desvincular: {error:?}"));
                return;
            }
            state.save_now();
            rebuild(&cards,&state,&window);
        });
        apps.append(&app_button);
    }
    titles.append(&apps);
    header.append(&titles);
    let rename=icon_button("open-menu-symbolic","Renomear o canal sem alterar os aplicativos");
    let context=ctx.clone();
    let cards_for_rename=cards.clone();
    let window_for_rename=parent.clone();
    let current_name=channel.title.clone();
    let channel_id=channel.id;
    rename.connect_clicked(move |_|{
        let context=context.clone();
        let cards=cards_for_rename.clone();
        let window=window_for_rename.clone();
        let dialog_parent=window.clone();
        prompt(&window,"Nome do canal","O título pertence ao usuário, não ao aplicativo.",
            &current_name,move |new_name|{
                let result=context.data.borrow_mut().registry.rename(channel_id,&new_name);
                match result {
                    Ok(())=>{context.save_now();rebuild(&cards,&context,&dialog_parent);},
                    Err(error)=>context.error(format!("Nome inválido ou repetido: {error:?}")),
                }
            });
    });
    header.append(&rename);
    c.append(&header);

    let input_meter=row(6);
    let track=gtk::Box::new(gtk::Orientation::Horizontal,0);
    track.add_css_class("bam-meter-track");
    track.set_size_request(87,9);
    track.set_tooltip_text(Some("Sem sinal real até integrar a captura PCM."));
    input_meter.append(&track);
    input_meter.append(&label("— dB","bam-channel-level-db"));
    c.append(&input_meter);
    let status=if channel.applications.is_empty() {"○ SEM APLICATIVO"} else {"◌ CONFIGURADO"};
    let state=label(status,"bam-status");
    state.add_css_class("bam-status-warn");
    c.append(&state);

    let settings=ctx.data.borrow().controls.channels
        .get(&channel.id).cloned().unwrap_or_default();
    let faders=row(7);
    faders.set_vexpand(true);
    let (m_box,monitor,m_value)=pair_fader("MONITOR",settings.monitor);
    let (s_box,stream,s_value)=pair_fader("STREAM",settings.stream);
    faders.append(&m_box);
    faders.append(&s_box);
    c.append(&faders);
    let suppress=Rc::new(Cell::new(false));
    {
        let ctx=ctx.clone();let m=monitor.clone();let s=stream.clone();
        let ml=m_value.clone();let sl=s_value.clone();let guard=suppress.clone();
        monitor.connect_value_changed(move |scale|
            fader_change(&ctx,channel_id,Fader::Monitor,scale,&m,&s,&ml,&sl,&guard));
    }
    {
        let ctx=ctx.clone();let m=monitor.clone();let s=stream.clone();
        let ml=m_value.clone();let sl=s_value.clone();let guard=suppress.clone();
        stream.connect_value_changed(move |scale|
            fader_change(&ctx,channel_id,Fader::Stream,scale,&m,&s,&ml,&sl,&guard));
    }

    let actions=row(6);
    actions.set_halign(gtk::Align::Center);
    let headphones=gtk::ToggleButton::new();
    headphones.set_child(Some(&gtk::Image::from_icon_name("audio-headphones-symbolic")));
    headphones.add_css_class("bam-icon-button");
    headphones.set_tooltip_text(Some("Monitor: zerar/restaurar preferências deste canal"));
    headphones.set_active(settings.monitor>0.);
    {
        let m=monitor.clone();
        let last=Rc::new(Cell::new(if settings.monitor>0.{
            f64::from(settings.monitor)*100.
        }else{100.}));
        let last_changed=last.clone();
        monitor.connect_value_changed(move |scale|{
            if scale.value()>0. {last_changed.set(scale.value());}
        });
        headphones.connect_toggled(move |button|
            m.set_value(if button.is_active(){last.get()}else{0.}));
    }
    actions.append(&headphones);
    let linked=gtk::ToggleButton::new();
    linked.set_child(Some(&gtk::Image::from_icon_name("insert-link-symbolic")));
    linked.add_css_class("bam-icon-button");
    linked.set_tooltip_text(Some("Vincular Monitor e Stream mantendo uma proporção positiva ao chegar a 0%"));
    linked.set_active(settings.linked);
    {
        let ctx=ctx.clone();
        linked.connect_toggled(move |button|{
            ctx.data.borrow_mut().controls.channel_mut(channel_id)
                .set_linked(button.is_active());
            ctx.save_later();
        });
    }
    actions.append(&linked);
    let stream_on=gtk::ToggleButton::new();
    stream_on.set_child(Some(&gtk::Image::from_icon_name("network-transmit-symbolic")));
    stream_on.add_css_class("bam-icon-button");
    stream_on.set_tooltip_text(Some("Incluir/excluir o canal da Stream (preferência, não afeta OBS nesta versão)"));
    stream_on.set_active(settings.stream_enabled);
    stream.set_sensitive(settings.stream_enabled);
    {
        let ctx=ctx.clone();let s=stream.clone();
        stream_on.connect_toggled(move |button|{
            s.set_sensitive(button.is_active());
            ctx.data.borrow_mut().controls.channel_mut(channel_id)
                .stream_enabled=button.is_active();
            ctx.save_later();
        });
    }
    actions.append(&stream_on);
    c.append(&actions);

    let manage=row(5);
    let associate=gtk::Button::with_label("+ App");
    associate.add_css_class("bam-small-button");
    associate.set_tooltip_text(Some("Associar aplicativo pelo identificador do PipeWire (vlc, zen, discord...)"));
    let remove=icon_button("user-trash-symbolic","Excluir canal vazio (não exclui aplicativos)");
    let context=ctx.clone();let cards_for_app=cards.clone();
    let win_for_app=parent.clone();
    associate.connect_clicked(move |_|{
        let context=context.clone();let cards=cards_for_app.clone();
        let win=win_for_app.clone();
        let dialog_parent=win.clone();
        prompt(&win,"Associar aplicativo","Identificador do aplicativo (ex.: vlc, zen, discord). Um por vez.",
            "",move |app|{
                let app=app.trim().to_string();
                match context.data.borrow_mut().registry.assign(channel_id,&app) {
                    Ok(_)=>{context.save_now();rebuild(&cards,&context,&dialog_parent);},
                    Err(error)=>context.error(format!("Aplicativo inválido: {error:?}")),
                }
            });
    });
    let context=ctx.clone();let cards_for_delete=cards.clone();
    let win_for_delete=parent.clone();
    remove.connect_clicked(move |_|{
        let result=context.data.borrow_mut().registry.delete_empty(channel_id);
        match result {
            Ok(_)=>{context.data.borrow_mut().controls.channels.remove(&channel_id);
                context.save_now();rebuild(&cards_for_delete,&context,&win_for_delete);},
            Err(error)=>context.error(format!("Remova primeiro os aplicativos: {error:?}")),
        }
    });
    manage.set_halign(gtk::Align::Center);
    manage.append(&associate);
    manage.append(&remove);
    c.append(&manage);
    c
}
fn rebuild(cards:&gtk::Box,ctx:&UiContext,parent:&gtk::ApplicationWindow){
    while let Some(child)=cards.first_child(){cards.remove(&child);}
    let channels:Vec<Channel>=ctx.data.borrow().registry.channels().cloned().collect();
    let count=channels.len();
    for ch in channels {cards.append(&build_card(ch,ctx,cards,parent));}
    if count<MAX_VISIBLE_CHANNELS {
        let add=gtk::Button::new();
        add.add_css_class("bam-add-card");
        add.set_size_request(CARD_WIDTH,CARD_HEIGHT);
        add.set_halign(gtk::Align::Start);
        let content=col(11);
        content.set_halign(gtk::Align::Center);
        content.set_valign(gtk::Align::Center);
        let plus=label("+","bam-add-plus");plus.set_xalign(0.5);
        content.append(&plus);
        let title=label("ADICIONAR CANAL","bam-add-title");title.set_xalign(0.5);
        content.append(&title);
        let hint=label("Até 8 canais","bam-add-hint");hint.set_xalign(0.5);
        content.append(&hint);
        add.set_child(Some(&content));
        let context=ctx.clone();let cards_for_click=cards.clone();let window=parent.clone();
        add.connect_clicked(move |_|{
            let context=context.clone();let cards=cards_for_click.clone();let win=window.clone();
            let suggested=format!("Canal {}",context.data.borrow().registry.channels().count()+1);
            let dialog_parent=win.clone();
            prompt(&win,"Adicionar canal","Escolha o nome do novo canal.",&suggested,
                move |name|{
                    match context.data.borrow_mut().registry.create(&name){
                        Ok(_)=>{context.save_now();rebuild(&cards,&context,&dialog_parent);},
                        Err(e)=>context.error(format!("Não foi possível criar canal: {e:?}")),
                    }
                });
        });
        cards.append(&add);
    }
}
fn output_row(ctx:&UiContext,title:&str,subtitle:&str,icon:&str,bus:Fader)->gtk::Box {
    let line=row(10);
    line.add_css_class("bam-output-row");
    let image=gtk::Image::from_icon_name(icon);
    image.add_css_class("bam-output-icon");
    line.append(&image);
    line.append(&label(title,"bam-output-name"));
    let device=label(subtitle,"bam-output-device");
    device.set_hexpand(true);
    device.set_ellipsize(gtk::pango::EllipsizeMode::End);
    line.append(&device);
    let unavailable=label("— dBFS","bam-output-meter-db");
    unavailable.set_tooltip_text(Some("Sem medição PCM: medidores não simulados."));
    line.append(&unavailable);
    let (initial,is_monitor)={
        let data=ctx.data.borrow();
        (match bus {
            Fader::Monitor=>data.controls.master_monitor,
            Fader::Stream=>data.controls.master_stream,
        },bus==Fader::Monitor)
    };
    let slider=gtk::Scale::with_range(gtk::Orientation::Horizontal,0.,100.,1.);
    slider.set_draw_value(false);
    slider.set_size_request(115,-1);
    slider.set_value(f64::from(initial)*100.);
    slider.add_css_class("bam-master-scale");
    slider.set_tooltip_text(Some("Prévia do master: valor persistido, não altera o som nesta versão"));
    let value=label(&format!("{}%",(initial*100.).round() as i32),"bam-master-value");
    let ctx=ctx.clone();
    let value_for_callback=value.clone();
    slider.connect_value_changed(move |scale|{
        let amount=(scale.value()/100.) as f32;
        if is_monitor {
            ctx.data.borrow_mut().controls.master_monitor=amount;
        }else{
            ctx.data.borrow_mut().controls.master_stream=amount;
        }
        value_for_callback.set_text(&format!("{}%",(amount*100.).round() as i32));
        ctx.save_later();
    });
    line.append(&slider);
    line.append(&value);
    line
}
fn build_window(app:&gtk::Application,smoke:bool) {
    let data=match UiData::open() {
        Ok(data)=>data,
        Err(error)=>{
            eprintln!("BAM GTK cannot read its private state: {error}");
            app.quit();
            return;
        }
    };
    let window=gtk::ApplicationWindow::builder()
        .application(app)
        .title("BAM — Bazzite Audio Mixer")
        .default_width(1160).default_height(750)
        .build();
    window.set_size_request(680,640);
    window.add_css_class("bam-window");
    let css=gtk::CssProvider::new();
    css.load_from_data(CSS);
    if let Some(display)=gdk::Display::default() {
        gtk::style_context_add_provider_for_display(&display,&css,
            gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
    }
    let root=col(0);
    window.set_child(Some(&root));
    let top=row(10);
    top.add_css_class("bam-top");
    let mark=label(" B ","bam-mark");
    top.append(&mark);
    top.append(&label("BAM — Bazzite Audio Mixer","bam-title"));
    top.append(&label("GTK4 Rust · Wave Link Classic / GNOME","bam-version"));
    let top_spacer=gtk::Box::new(gtk::Orientation::Horizontal,0);
    top_spacer.set_hexpand(true);
    top.append(&top_spacer);
    top.append(&label("● PRÉVIA VISUAL","bam-offline"));
    root.append(&top);

    // The same centered natural-width workspace as the approved GNOME revision.
    let workspace=col(0);
    workspace.set_halign(gtk::Align::Center);
    workspace.set_hexpand(false);
    workspace.set_vexpand(true);
    root.append(&workspace);
    let stage=col(8);
    stage.add_css_class("bam-stage");
    workspace.append(&stage);
    let stage_header=row(8);
    stage_header.append(&label("INPUTS","bam-section-title"));
    stage_header.append(&label("Canais com nomes independentes dos aplicativos","bam-subtle"));
    stage.append(&stage_header);

    let cards=row(10);
    cards.set_halign(gtk::Align::Start);
    let scroller=gtk::ScrolledWindow::new();
    scroller.add_css_class("bam-strip-scroll");
    scroller.set_policy(gtk::PolicyType::Automatic,gtk::PolicyType::Never);
    scroller.set_min_content_width(610);
    scroller.set_max_content_width(930);
    scroller.set_propagate_natural_width(true);
    scroller.set_propagate_natural_height(true);
    scroller.set_child(Some(&cards));
    stage.append(&scroller);
    let spacer=gtk::Box::new(gtk::Orientation::Vertical,0);
    spacer.set_vexpand(true);
    workspace.append(&spacer);

    let output=col(5);
    output.add_css_class("bam-output-section");
    output.append(&label("OUTPUTS","bam-section-title"));
    workspace.append(&output);
    let foot=row(8);
    foot.add_css_class("bam-foot");
    let feedback=label("GTK4 Rust: altere canais e faders; o som ainda não será afetado.",
        "bam-foot-text");
    feedback.set_hexpand(true);
    foot.append(&feedback);
    foot.append(&label("Medidores: indisponíveis nesta versão","bam-subtle"));
    root.append(&foot);

    let ctx=UiContext {
        data:Rc::new(RefCell::new(data)),
        pending_save:Rc::new(RefCell::new(None)),
        feedback,
    };
    // Persist the initial blank channels as soon as the GUI opens. Also lets
    // headless smoke runs validate the exact same state that a user will edit.
    ctx.save_now();
    rebuild(&cards,&ctx,&window);
    output.append(&output_row(&ctx,"MONITOR MIX",
        "Saída física • integração pendente","audio-headphones-symbolic",Fader::Monitor));
    output.append(&output_row(&ctx,"STREAM MIX",
        "OBS • integração pendente","network-transmit-symbolic",Fader::Stream));
    let ctx_close=ctx.clone();
    window.connect_close_request(move |_|{
        ctx_close.save_now();
        glib::Propagation::Proceed
    });
    window.present();
    if smoke {
        let app=app.clone();
        glib::timeout_add_local_once(Duration::from_secs(2),move||app.quit());
    }
}
fn main() {
    if unsafe{libc::geteuid()}==0 {
        eprintln!("BAM GTK refuses to run with sudo/root");
        std::process::exit(2);
    }
    let smoke=std::env::args().any(|arg|arg=="--smoke-test");
    let app=gtk::Application::builder()
        .application_id("io.github.bam.AudioMixerRust")
        .build();
    app.connect_activate(move |app|build_window(app,smoke));
    // GApplication parses argv itself; omit our private --smoke-test flag.
    app.run_with_args(&["bam-gtk"]);
}
