(function(){
  var root=document.documentElement;
  var nodes=document.querySelectorAll('[data-en]');
  nodes.forEach(function(el){el.setAttribute('data-zh',el.innerHTML);});
  var alts=document.querySelectorAll('[data-en-alt]');
  alts.forEach(function(el){el.setAttribute('data-zh-alt',el.getAttribute('alt')||'');});
  var titles={zh:document.title,en:'Prismdub · Batch multilingual dubbing for short videos'};
  var btns=document.querySelectorAll('.lang button');

  function setLang(lang){
    nodes.forEach(function(el){el.innerHTML=el.getAttribute(lang==='en'?'data-en':'data-zh');});
    alts.forEach(function(el){el.setAttribute('alt',el.getAttribute(lang==='en'?'data-en-alt':'data-zh-alt'));});
    root.lang=lang==='en'?'en':'zh-CN';
    document.title=titles[lang];
    btns.forEach(function(b){b.setAttribute('aria-pressed',b.dataset.lang===lang?'true':'false');});
    try{localStorage.setItem('prismdub-lang',lang);}catch(e){}
  }
  btns.forEach(function(b){b.addEventListener('click',function(){setLang(b.dataset.lang);});});
  var saved=null;try{saved=localStorage.getItem('prismdub-lang');}catch(e){}
  if(saved==='en')setLang('en');

  // topbar border
  var bar=document.querySelector('.topbar');
  function onScroll(){bar.classList.toggle('scrolled',window.scrollY>8);}
  window.addEventListener('scroll',onScroll,{passive:true});onScroll();

  // lightbox
  var lb=document.getElementById('lightbox');
  var lbImg=lb.querySelector('img');
  var lbCap=lb.querySelector('p');
  var lastFocus=null;
  document.querySelectorAll('.shot').forEach(function(s){
    s.addEventListener('click',function(){
      var img=s.querySelector('img');
      lastFocus=s;
      lbImg.src=img.getAttribute('src');
      lbImg.alt=img.alt;
      lbCap.textContent=img.alt;
      lb.classList.add('open');
      lb.setAttribute('aria-hidden','false');
      lb.querySelector('.close').focus();
    });
  });
  function close(){
    lb.classList.remove('open');
    lb.setAttribute('aria-hidden','true');
    if(lastFocus)lastFocus.focus();
  }
  lb.addEventListener('click',function(e){if(e.target!==lbImg)close();});
  document.addEventListener('keydown',function(e){if(e.key==='Escape'&&lb.classList.contains('open'))close();});

  // reveal
  var rv=document.querySelectorAll('.reveal');
  if('IntersectionObserver' in window){
    var io=new IntersectionObserver(function(es){es.forEach(function(en){if(en.isIntersecting){en.target.classList.add('in');io.unobserve(en.target);}});},{threshold:.12,rootMargin:'0px 0px -40px 0px'});
    rv.forEach(function(el){io.observe(el);});
  }else{rv.forEach(function(el){el.classList.add('in');});}
})();
