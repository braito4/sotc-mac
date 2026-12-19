/* GPL-2.0-or-later. Local macOS presentation for the optional save host.
 * Guest layouts and mode semantics follow the supplied SotC-PC runtime_services.c
 * and the retail header checks in bootstrap_dialogs.c. The UI never opens files. */
#ifndef SOTC_SAVE_DIALOG_H
#define SOTC_SAVE_DIALOG_H
#include "bootstrap_savedata_trial.h"
#include <CoreFoundation/CFUserNotification.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <pthread.h>
#include <time.h>

#define DIALOG_ERROR(n) ((int32_t)(UINT32_C(0x80b80000) | (n)))
enum { SLOT_LIMIT=128, PARAM_BYTES=1328 };
typedef struct {
    uint8_t base[48];
    uint32_t size, mode, display, padding;
    uintptr_t animation, items, user_message, system_message, error, progress, context;
    uint8_t reserved[32];
} SaveRequest;
typedef struct {
    int32_t user, padding;
    uintptr_t title, names;
    uint32_t count, pad;
    uintptr_t new_slot;
} SaveItems;
typedef struct {
    uint32_t mode, result, button, padding;
    uintptr_t name, param, context;
} SaveResult;
_Static_assert(sizeof(SaveRequest)==152 && offsetof(SaveRequest,context)==112,"save request");
_Static_assert(offsetof(SaveItems,new_slot)==32 && offsetof(SaveResult,context)==32,"save result");

static pthread_mutex_t dialog_lock=PTHREAD_MUTEX_INITIALIZER;
static int common_ready;
static struct {
    unsigned status, mode, button, canceled, count, selected, affirm_default;
    uintptr_t context;
    char names[SLOT_LIMIT+1][32];
    CFUserNotificationRef notification;
    uint64_t deadline;
} dialog;

static int load_field(void *out,uintptr_t address,size_t n) {
    return address && address<=UINTPTR_MAX-n && bb_read_memory(out,address,n)==n;
}
static int store_field(uintptr_t address,const void *data,size_t n) {
    return address && address<=UINTPTR_MAX-n &&
        mach_vm_write(mach_task_self(),address,(vm_offset_t)data,(mach_msg_type_number_t)n)==KERN_SUCCESS;
}
static void dismiss_notification(void) {
    if (dialog.notification) {
        CFUserNotificationCancel(dialog.notification);
        CFRelease(dialog.notification);
        dialog.notification=NULL;
    }
}
static void finish_prompt(int accept,unsigned index) {
    if (dialog.mode==1) {
        dialog.canceled=!accept || index>=dialog.count;
        dialog.button=dialog.canceled ? 0 : 1;
        dialog.selected=dialog.canceled ? 0 : index;
    } else {
        dialog.button=accept ? 1 : 2;
    }
    dialog.status=3;
    printf("Save dialog: mode=%u button=%u canceled=%u\n",dialog.mode,dialog.button,dialog.canceled);
}

static int show_prompt(CFStringRef title,CFStringRef text,CFArrayRef choices,CFStringRef action) {
    /* Cancel is the default for any operation requiring consent. */
    const void *keys[]={kCFUserNotificationAlertHeaderKey,kCFUserNotificationAlertMessageKey,
        kCFUserNotificationDefaultButtonTitleKey,kCFUserNotificationAlternateButtonTitleKey,
        kCFUserNotificationPopUpTitlesKey};
    const void *values[]={title,text,action ? CFSTR("Cancelar") : CFSTR("Aceptar"),action,choices};
    CFDictionaryRef options=CFDictionaryCreate(NULL,keys,values,choices ? 5 : action ? 4 : 3,
        &kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
    if (!options) return -1;
    SInt32 error=0;
    dialog.notification=CFUserNotificationCreate(NULL,120,kCFUserNotificationNoteAlertLevel,&error,options);
    CFRelease(options);
    if (!dialog.notification || error) {
        dismiss_notification();
        fprintf(stderr,"Save dialog: native prompt unavailable (%d)\n",error);
        return -1;
    }
    dialog.affirm_default=!action;
    dialog.deadline=clock_gettime_nsec_np(CLOCK_UPTIME_RAW)+UINT64_C(120000000000);
    dialog.status=2;
    return 0;
}
static int32_t list_slots(const SaveRequest *request) {
    SaveItems items;
    if (!load_field(&items,request->items,sizeof(items)) || items.user!=1 ||
        items.count>SLOT_LIMIT || (items.count && !items.names)) return DIALOG_ERROR(10);
    if (items.title) {
        char title[10];
        if (!load_field(title,items.title,sizeof(title)) || memcmp(title,"CUSA08809",10)) return DIALOG_ERROR(10);
    }
    if (request->display!=1 && request->display!=2) {
        finish_prompt(0,0); /* No deletion or other destructive slot operations. */
        return 0;
    }
    const int saving=request->display==1;
    char names[SLOT_LIMIT][32];
    if (items.count && !load_field(names,items.names,items.count*32)) return DIALOG_ERROR(10);
    CFMutableArrayRef choices=CFArrayCreateMutable(NULL,0,&kCFTypeArrayCallBacks);
    if (!choices) return DIALOG_ERROR(15);
    if (saving && items.new_slot) {
        CFArrayAppendValue(choices,CFSTR("Nueva partida guardada"));
        ++dialog.count;
    }
    for (unsigned i=0;i<items.count;++i) {
        unsigned char metadata[PARAM_BYTES];
        if (sotc_save_read_slot(names[i],metadata,sizeof(metadata))) continue;
        int64_t stamp;
        memcpy(&stamp,metadata+1288,sizeof(stamp));
        time_t when=(time_t)stamp;
        struct tm local;
        char date[32]="",label[224];
        if (stamp>0 && localtime_r(&when,&local)) strftime(date,sizeof(date),"%d/%m/%Y %H:%M",&local);
        snprintf(label,sizeof(label),"%.31s  %s  %.127s",names[i],date,(const char*)metadata+128);
        CFStringRef item=CFStringCreateWithCString(NULL,label,kCFStringEncodingUTF8);
        if (!item) item=CFStringCreateWithCString(NULL,names[i],kCFStringEncodingASCII);
        if (!item) { CFRelease(choices); return DIALOG_ERROR(15); }
        CFArrayAppendValue(choices,item);
        CFRelease(item);
        memcpy(dialog.names[dialog.count++],names[i],32);
    }
    if (!dialog.count) finish_prompt(0,0);
    else if (show_prompt(saving ? CFSTR("Guardar partida") : CFSTR("Cargar partida"),
                         saving ? CFSTR("Elige una ranura. Usar una existente puede sobrescribirla.") :
                                  CFSTR("Elige la partida que quieres continuar."),
                         choices,saving ? CFSTR("Guardar") : CFSTR("Cargar"))) finish_prompt(0,0);
    CFRelease(choices);
    return 0;
}
static int32_t open_dialog(const SaveRequest *request) {
    if (!dialog.status) return DIALOG_ERROR(3);
    if (dialog.status==2) return DIALOG_ERROR(5);
    memset(&dialog,0,sizeof(dialog));
    dialog.status=1;
    dialog.mode=request->mode;
    dialog.context=request->context;
    dialog.button=1;
    printf("Save dialog: open mode=%u display=%u\n",request->mode,request->display);
    if (request->mode==1) return list_slots(request);
    if (request->mode==5) {
        /* A progress notification does not report a successful filesystem operation. */
        dialog.status=3;
        return 0;
    }
    CFStringRef message=NULL, action=NULL, owned=NULL;
    uint32_t type=0;
    if (request->mode==3 && load_field(&type,request->system_message,sizeof(type))) {
        if (type==3 || type==2) {
            message=type==3 ? CFSTR("¿Sobrescribir la partida seleccionada?") : CFSTR("¿Confirmar la operación?");
            action=CFSTR("Confirmar");
        } else if (type==4 || type==8 || type==14) {
            message=CFSTR("No hay espacio suficiente para guardar la partida.");
        } else {
            message=owned=CFStringCreateWithFormat(NULL,NULL,CFSTR("Mensaje de guardado del juego (%u)."),type);
        }
    } else if (request->mode==4 && load_field(&type,request->error,sizeof(type))) {
        message=owned=CFStringCreateWithFormat(NULL,NULL,CFSTR("El juego ha comunicado el error de guardado 0x%08x."),type);
    } else if (request->mode==2) {
        struct {uint32_t buttons,kind; uintptr_t text;} user;
        if (!load_field(&user,request->user_message,sizeof(user)) || user.buttons>3) return DIALOG_ERROR(10);
        char text[1024];
        size_t n=0;
        while (n<sizeof(text) && user.text<=UINTPTR_MAX-n && load_field(&text[n],user.text+n,1)) {
            if (!text[n]) {
                if (n) message=owned=CFStringCreateWithCString(NULL,text,kCFStringEncodingUTF8);
                break;
            }
            ++n;
        }
        if (user.buttons==1 || user.buttons==3) action=CFSTR("Confirmar");
    }
    if (!message) return DIALOG_ERROR(10);
    int failed=show_prompt(CFSTR("Partidas de SotC"),message,NULL,action);
    if (owned) CFRelease(owned);
    if (failed) finish_prompt(0,0);
    return 0;
}
static int32_t trial_dialog_open(const void *p) {
    SaveRequest request;
    if (!load_field(&request,(uintptr_t)p,sizeof(request))) return DIALOG_ERROR(13);
    pthread_mutex_lock(&dialog_lock);
    int32_t result=open_dialog(&request);
    pthread_mutex_unlock(&dialog_lock);
    return result;
}
static int32_t trial_common_init(void) {
    pthread_mutex_lock(&dialog_lock);
    common_ready=1;
    pthread_mutex_unlock(&dialog_lock);
    return 0;
}
static int32_t trial_ready(void) {
    pthread_mutex_lock(&dialog_lock);
    int ready=dialog.status!=0;
    pthread_mutex_unlock(&dialog_lock);
    return ready;
}
static int32_t trial_dialog_init(void) {
    pthread_mutex_lock(&dialog_lock);
    int32_t result=!common_ready ? DIALOG_ERROR(1) : dialog.status ? DIALOG_ERROR(4) : 0;
    if (!result) dialog.status=1;
    pthread_mutex_unlock(&dialog_lock);
    return result;
}
static int32_t trial_dialog_status(void) {
    pthread_mutex_lock(&dialog_lock);
    if (dialog.status==2) {
        CFOptionFlags response=0;
        SInt32 error=CFUserNotificationReceiveResponse(dialog.notification,0.001,&response);
        if (!error) {
            CFRelease(dialog.notification);
            dialog.notification=NULL;
            CFOptionFlags yes=dialog.affirm_default ? kCFUserNotificationDefaultResponse : kCFUserNotificationAlternateResponse;
            finish_prompt((response&3)==yes,(unsigned)(response>>24)&255);
        } else if (clock_gettime_nsec_np(CLOCK_UPTIME_RAW)>=dialog.deadline) {
            dismiss_notification();
            finish_prompt(0,0);
        }
    }
    int32_t status=dialog.status;
    pthread_mutex_unlock(&dialog_lock);
    return status;
}
static int32_t trial_dialog_close(int terminate) {
    pthread_mutex_lock(&dialog_lock);
    int32_t result=dialog.status ? 0 : DIALOG_ERROR(3);
    if (dialog.status==2) { dismiss_notification(); finish_prompt(0,0); }
    if (terminate) memset(&dialog,0,sizeof(dialog));
    pthread_mutex_unlock(&dialog_lock);
    return result;
}
static int32_t trial_dialog_result(void *output) {
    SaveResult result;
    pthread_mutex_lock(&dialog_lock);
    int32_t error=DIALOG_ERROR(3);
    if (dialog.status!=3) goto done;
    error=DIALOG_ERROR(13);
    if (!load_field(&result,(uintptr_t)output,sizeof(result))) goto done;
    result.mode=dialog.mode;
    result.result=dialog.canceled;
    result.button=dialog.button;
    result.context=dialog.context;
    if (dialog.mode==1 && dialog.canceled && result.name) {
        if (!store_field(result.name,(const char[32]){0},32)) goto done;
    } else if (dialog.mode==1) {
        const char *name=dialog.names[dialog.selected];
        unsigned char metadata[PARAM_BYTES]={0};
        if (*name && sotc_save_read_slot(name,metadata,sizeof(metadata))) {
            error=DIALOG_ERROR(10);
            goto done;
        }
        if (result.name && !store_field(result.name,name,32)) goto done;
        if (result.param && !store_field(result.param,metadata,sizeof(metadata))) goto done;
    }
    if (!store_field((uintptr_t)output,&result,sizeof(result))) goto done;
    error=0;
done:
    pthread_mutex_unlock(&dialog_lock);
    return error;
}
#endif
