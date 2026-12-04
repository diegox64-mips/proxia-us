function getCookie(name) {
    var cookieValue = null;
    if (document.cookie && document.cookie !== '') {
        var cookies = document.cookie.split(';');
        for (var i = 0; i < cookies.length; i++) {
            var cookie = jQuery.trim(cookies[i]);
            if (cookie.substring(0, name.length + 1) === (name + '=')) {
                cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                break;
            }
        }
    }
    return cookieValue;
}

function csrfSafeMethod(method) {
    return (/^(GET|HEAD|OPTIONS|TRACE)$/.test(method));
}
var csrftoken = getCookie('csrftoken');
$.ajaxSetup({
    beforeSend: function(xhr, settings) {
        if (!csrfSafeMethod(settings.type) && !this.crossDomain) {
            xhr.setRequestHeader("X-CSRFToken", csrftoken);
        }
    }
});

var SPMaskBehavior = function (val) {
    return val.replace(/\D/g, '').length === 11 ? '(00) 00000-0000' : '(00) 0000-00009';
  },
  spOptions = {
    onKeyPress: function(val, e, field, options) {
        field.mask(SPMaskBehavior.apply({}, arguments), options);
    }
};
  
$('.phonenumber').mask(SPMaskBehavior, spOptions);
    
function setUserWorkspace(event) {   
    if (event.target.value == "plantao_manha"  || event.target.value == "plantao_tarde" || event.target.value == "homeoffice") {
        $.ajax({
            url: '/api/internal/user-workspace/',
            type: 'POST',
            data:{ space: event.target.value },
            dataType: "json"
        });
    }
}
    
//Create Alert
function CreateAlert(id, date, type) {
    let alertType = type ?? "return_call";
    let finalDate = date ?? $('#createAlert').val();

    if (!finalDate) {
        alert('Informe a data e a hora do alerta.');
        return;
    }

    $.ajax({
        url: '/api/internal/alerts/',
        type: 'POST',
        data:{ lead: id, date: finalDate, alertType: alertType },
        dataType: "json",
        success: function(data) {
            if (alertType == "return_call") {
                $('#CreateAlertModal').modal('hide');
            } else {
                $('#SignatureStatusAlertModal').modal('hide');
            }
        },
        error: function(xhr) {
            alert((xhr.responseJSON && xhr.responseJSON.error) || 'Não foi possível criar o alerta.');
        }
    });
}

//Send notify with sweetalert2
function swalNotify(type, text, url){  
    alert(text);
    location.href = url;
}

$("form").on("submit", function(event){
    var submitter = event.originalEvent && event.originalEvent.submitter;
    $(this).find("button").not(submitter).attr('disabled', true);
});

if ($("#notification-count").length) {
    $.getJSON('/api/internal/notifications/', function(data) {
        if (data.length > 0) {
            $("#notification-count").show();
            $("#notification-count").html(`<span style="background-color: #fd7f18; font-size: 1rem; padding: 0.3em 0.7em; width: 50px; height: 50px; border-radius:50%">${data.length}</span>`);
            data.forEach(e => {
                $("#dropdown-notifications").append(`
                    <li class="drop-notifications" style="border-radius: 4px; padding: 10px; background-color: #0005fa !important;">
                        <a target="_blank" href="/notifications/${e.pk}" style="border-radius: 4px; background-color: #3B93C1 !important">
                            <strong>${e.title}</strong>
                            <p style="margin-bottom: 0; margin-top: 0.3em;">${e.description}</p>
                        </a>
                    </li>`
                );
            });

            $("#dropdown-notifications").append('<p style="margin-top: 0.5em;" class="text-center">Visualizar todas</p>');
        } else {
            $("#notification-count").hide();
            $("#dropdown-notifications").html('<p style="margin-top: 0.5em;" class="text-center">Sem nenhuma notificação</p>');
        }
    });
}
